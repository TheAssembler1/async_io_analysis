// CheckPointPDC.C -- SW4 checkpoint write / restart read through the PDC
// native API (hpc-io/pdc, pinned in bench/deps/versions.sh). SKELETON:
// written against the PDC headers at the pinned commit, not yet compiled or
// run (needs PDC + Mercury; see bench/apps/sw4/pdc/DESIGN.md).
//
// Copied into <sw4>/src by bench/apps/sw4/build.sh when SW4_WITH_PDC=1, on top
// of patches/0001 (timers, restart prefetch) and pdc/0002-pdc-hooks.patch
// (declarations in CheckPoint.h, dispatch in solve.C/setupRun.C, the
// `checkpoint ... pdc=1` input option and the Makefile object/flags).
//
// Layout mirrors write_checkpoint_hdf5(): per grid g one 1-D double object per
// field (Um<g>, U<g>, VEM<g>_m<m>, VE<g>_m<m>) of length sum over ranks of
// 3*npts(window); rank r owns [myoff, myoff+npts). Object names are
// "<checkpoint file name>/<field>" inside one container "sw4ckpt". The HDF5
// header attributes become object tags on "<file>/Um0".
//
// Async semantics (= the HDF5 async path): transfers are started at the
// checkpoint and waited for at the next checkpoint (finalize_pdc), so the
// transfer to the PDC servers overlaps the following compute interval. The
// restart read is started in EW::setupRun (prefetch_restart_pdc) and waited for
// in read_checkpoint_pdc.
#ifdef USE_PDC
#include <mpi.h>

#include <cstring>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "CheckPoint.h"
#include "EW.h"
#include "Require.h"
#include "pdc_cxx.h"

namespace {
const char* kContName = "sw4ckpt";

std::vector<std::string> field_names(int g, int nmech) {
  std::vector<std::string> nm;
  nm.push_back("Um" + std::to_string(g));
  nm.push_back("U" + std::to_string(g));
  for (int m = 0; m < nmech; m++) {
    nm.push_back("VEM" + std::to_string(g) + "_m" + std::to_string(m));
    nm.push_back("VE" + std::to_string(g) + "_m" + std::to_string(m));
  }
  return nm;
}

void read_tag(pdcid_t obj, const char* name, void* out, size_t size) {
  void* v = NULL;
  pdc_var_type_t ty;
  psize_t vs = 0;
  bool ok = PDCobj_get_tag(obj, (char*)name, &v, &ty, &vs) == SUCCEED && v != NULL && vs == size;
  CHECK_INPUT(ok, "CheckPoint: PDC tag missing or of the wrong size: " << name);
  memcpy(out, v, size);
}
}  // namespace

//-----------------------------------------------------------------------
// PDCinit + container (collective). Called lazily by the first PDC call.
void CheckPoint::init_pdc() {
  if (m_pdc_id != 0) return;
  m_pdc_id = PDCinit("pdc");
  CHECK_INPUT(m_pdc_id > 0, "CheckPoint: PDCinit failed (servers running?)");
  pdcid_t cprop = PDCprop_create(PDC_CONT_CREATE, m_pdc_id);
  // CONFIRM: open-or-create; a restart job opens the container the writer
  // created (same PDC server session, or servers restarted with `restart`).
  m_pdc_cont = PDCcont_open_coll(kContName, m_pdc_id, MPI_COMM_WORLD);
  if (m_pdc_cont <= 0)
    m_pdc_cont = PDCcont_create_coll(kContName, cprop, MPI_COMM_WORLD);
  PDCprop_close(cprop);
  CHECK_INPUT(m_pdc_cont > 0, "CheckPoint: PDC container open/create failed");
}

//-----------------------------------------------------------------------
// Hand every PDC server's region cache to the file system and wait for it.
// PDC's flush_obj_all handler replies first and only then writes the cache
// (PDC 1e42fbf, pdc_client_server_common.c), and a server runs one handler at
// a time (no ENABLE_MULTITHREAD), so the second flush-all is answered only
// after the first flush has finished. Same as src/io_pdc.c (f4766df).
// Collective; returns the seconds spent.
static double pdc_flush_all_wait() {
  MPI_Barrier(MPI_COMM_WORLD);
  double t0 = MPI_Wtime();
  int rank;
  MPI_Comm_rank(MPI_COMM_WORLD, &rank);
  if (rank == 0) {
    PDCobj_flush_all_start();
    PDCobj_flush_all_start();
  }
  MPI_Barrier(MPI_COMM_WORLD);
  double t = MPI_Wtime() - t0;
  if (rank == 0) fprintf(stderr, "aio: pdc final flush to storage %.3f s\n", t);
  return t;
}

//-----------------------------------------------------------------------
// Wait for the previous checkpoint's transfers, release everything (sets
// aio_t_wait). Also called at the end of the run.
void CheckPoint::finalize_pdc() {
  double t0 = MPI_Wtime();
  if (!m_pdc_xfer.empty()) {
    PDCregion_transfer_wait_all(m_pdc_xfer.data(), (int)m_pdc_xfer.size());
    for (auto x : m_pdc_xfer) PDCregion_transfer_close(x);
    // With PDC_SERVER_CACHE=ON the wait returns when the data is in server
    // memory; the servers write it out when idle (3 s) and at the end of the
    // run (close_server, after the timed run). AIO_SW4_PDC_FLUSH=1 waits for the
    // write to storage at every checkpoint.
    if (getenv("AIO_SW4_PDC_FLUSH") && atoi(getenv("AIO_SW4_PDC_FLUSH")))
      pdc_flush_all_wait();
  }
  for (auto r : m_pdc_regs) PDCregion_close(r);
  for (auto o : m_pdc_objs) PDCobj_close(o);
  for (auto b : m_pdc_bufs) delete[] b;
  m_pdc_xfer.clear();
  m_pdc_regs.clear();
  m_pdc_objs.clear();
  m_pdc_bufs.clear();
  aio_t_wait = MPI_Wtime() - t0;
}

//-----------------------------------------------------------------------
void CheckPoint::write_checkpoint_pdc(float_sw4 a_time, int a_cycle,
                                      std::vector<Sarray>& a_Um,
                                      std::vector<Sarray>& a_U,
                                      std::vector<Sarray*>& a_AlphaVEm,
                                      std::vector<Sarray*>& a_AlphaVE) {
  init_pdc();
  std::stringstream fileSuffix;
  compute_file_suffix(a_cycle, fileSuffix);
  const std::string base = fileSuffix.str();
  int myrank, nrank;
  MPI_Comm_rank(MPI_COMM_WORLD, &myrank);
  MPI_Comm_size(MPI_COMM_WORLD, &nrank);
  double stime = MPI_Wtime();

  finalize_pdc();  // previous checkpoint
  const double t_after_wait = MPI_Wtime();
  // Keep the last two checkpoints, like cycle_checkpoints() for files:
  // PDCobj_del the objects of the checkpoint before the previous one.
  m_pdc_ckpts.push_back(base);
  if (m_pdc_ckpts.size() > 2) {
    const std::string old = m_pdc_ckpts.front();
    m_pdc_ckpts.erase(m_pdc_ckpts.begin());
    for (int g = 0; g < mEW->mNumberOfGrids; g++)
      for (auto& f : field_names(g, mEW->getNumberOfMechanisms())) {
        // CONFIRM: PDCobj_del semantics with several clients; rank 0 deletes.
        if (myrank == 0) {
          pdcid_t o = PDCobj_open((old + "/" + f).c_str(), m_pdc_id);
          if (o > 0) PDCobj_del(o);
        }
      }
  }

  // ---- data movement + packing (identical to the HDF5 path) ----
  double t_dm0 = MPI_Wtime();
  std::vector<float_sw4*> bufs;
  std::vector<std::string> names;
  std::vector<int> bgrid;
  pack_checkpoint(a_Um, a_U, a_AlphaVEm, a_AlphaVE, bufs, names, bgrid);
  aio_t_datamove = MPI_Wtime() - t_dm0;

  // ---- object create + transfer start (io_issue_s) ----
  aio_bytes = 0;
  std::vector<uint64_t> npts(mEW->mNumberOfGrids), myoff(mEW->mNumberOfGrids),
      total(mEW->mNumberOfGrids);
  for (int g = 0; g < mEW->mNumberOfGrids; g++) {
    unsigned long long n = 3ULL * (mWindow[g][1] - mWindow[g][0] + 1) *
                           (mWindow[g][3] - mWindow[g][2] + 1) *
                           (mWindow[g][5] - mWindow[g][4] + 1);
    unsigned long long off = 0, tot = 0;
    MPI_Exscan(&n, &off, 1, MPI_UNSIGNED_LONG_LONG, MPI_SUM, MPI_COMM_WORLD);
    if (myrank == 0) off = 0;
    MPI_Allreduce(&n, &tot, 1, MPI_UNSIGNED_LONG_LONG, MPI_SUM, MPI_COMM_WORLD);
    npts[g] = n;
    myoff[g] = off;
    total[g] = tot;
  }
  pdcid_t oprop = PDCprop_create(PDC_OBJ_CREATE, m_pdc_id);
  PDCprop_set_obj_type(oprop, sizeof(float_sw4) == 8 ? PDC_DOUBLE : PDC_FLOAT);
  PDCprop_set_obj_app_name(oprop, (char*)"sw4");
  // No PDCprop_set_obj_time_step: PDCobj_open looks for time step 0 only, so a restart (and the
  // deletion of old checkpoints) would not find the object. The cycle is part of the name.
  // CONFIRM: PDC_REGION_LOCAL keeps each rank's region on a node-local server
  // (closest analogue of the HDF5 file-per-checkpoint, no aggregation);
  // PDC_REGION_STATIC spreads every region over all servers.
  PDCprop_set_obj_transfer_region_type(oprop, PDC_REGION_LOCAL);
  for (size_t i = 0; i < bufs.size(); i++) {
    int g = bgrid[i];
    uint64_t dims = total[g];
    PDCprop_set_obj_dims(oprop, 1, &dims);
    std::string oname = base + "/" + names[i];
    pdcid_t obj = PDCobj_create_coll(m_pdc_cont, oname.c_str(), oprop, 0,
                                     MPI_COMM_WORLD);
    CHECK_INPUT(obj > 0, "PDCobj_create_coll failed: " << oname);
    if (i == 0 && myrank == 0) {  // header, as HDF5 attributes
      int ng = mEW->mNumberOfGrids, nm = mEW->getNumberOfMechanisms();
      double t = a_time, dt = mEW->getTimeStep();
      PDCobj_put_tag(obj, (char*)"time", &t, PDC_DOUBLE, sizeof(t));
      PDCobj_put_tag(obj, (char*)"dt", &dt, PDC_DOUBLE, sizeof(dt));
      PDCobj_put_tag(obj, (char*)"cycle", &a_cycle, PDC_INT, sizeof(int));
      PDCobj_put_tag(obj, (char*)"ngrid", &ng, PDC_INT, sizeof(int));
      PDCobj_put_tag(obj, (char*)"nmesh", &nm, PDC_INT, sizeof(int));
      PDCobj_put_tag(obj, (char*)"nrank", &nrank, PDC_INT, sizeof(int));
    }
    uint64_t loff = 0, roff = myoff[g], sz = npts[g];
    pdcid_t lreg = PDCregion_create(1, &loff, &sz);
    pdcid_t rreg = PDCregion_create(1, &roff, &sz);
    pdcid_t x = PDCregion_transfer_create(bufs[i], PDC_WRITE, obj, lreg, rreg);
    m_pdc_objs.push_back(obj);
    m_pdc_regs.push_back(lreg);
    m_pdc_regs.push_back(rreg);
    m_pdc_xfer.push_back(x);
    m_pdc_bufs.push_back(bufs[i]);
    aio_bytes += sz * sizeof(float_sw4);
  }
  PDCprop_close(oprop);
  // CONFIRM: _coll variant aggregates requests per server; benchmark both.
  PDCregion_transfer_start_all(m_pdc_xfer.data(), (int)m_pdc_xfer.size());
  if (!m_async_pdc) finalize_pdc();  // AIO_MODE=sync: wait now (aio_t_wait)
  double etime = MPI_Wtime();
  aio_t_issue = (etime - t_after_wait) - aio_t_datamove -
                (m_async_pdc ? 0.0 : aio_t_wait);
  if (myrank == 0)
    std::cout << "Written PDC checkpoint " << base << ", " << etime - stime
              << " seconds" << std::endl;
}

//-----------------------------------------------------------------------
// Restart: open objects and start PDC_READ transfers. overlapped: called early, from EW::setupRun
// (async); otherwise from read_checkpoint_pdc (AIO_SW4_RESTART_PREFETCH=0, the sync baseline).
void CheckPoint::prefetch_restart_pdc(bool overlapped) {
  if (!mDoRestart || !mUsePDC || m_rd_prefetched) return;
  const char* e = getenv("AIO_SW4_RESTART_PREFETCH");
  if (overlapped && e != NULL && atoi(e) == 0) return;
  double t0 = MPI_Wtime();
  init_pdc();
  compute_windows();
  aio_bytes = 0;
  int myrank;
  MPI_Comm_rank(MPI_COMM_WORLD, &myrank);
  for (int g = 0; g < mEW->mNumberOfGrids; g++) {
    unsigned long long n = 3ULL * (mWindow[g][1] - mWindow[g][0] + 1) *
                           (mWindow[g][3] - mWindow[g][2] + 1) *
                           (mWindow[g][5] - mWindow[g][4] + 1);
    unsigned long long off = 0;
    MPI_Exscan(&n, &off, 1, MPI_UNSIGNED_LONG_LONG, MPI_SUM, MPI_COMM_WORLD);
    if (myrank == 0) off = 0;
    for (auto& f : field_names(g, mEW->getNumberOfMechanisms())) {
      std::string oname = mRestartFile + "/" + f;
      pdcid_t obj = PDCobj_open_coll(oname.c_str(), m_pdc_id, MPI_COMM_WORLD);
      CHECK_INPUT(obj > 0, "PDCobj_open_coll failed: " << oname);
      float_sw4* buf = new float_sw4[n];
      uint64_t loff = 0, roff = off, sz = n;
      pdcid_t lreg = PDCregion_create(1, &loff, &sz);
      pdcid_t rreg = PDCregion_create(1, &roff, &sz);
      m_pdc_xfer.push_back(
          PDCregion_transfer_create(buf, PDC_READ, obj, lreg, rreg));
      m_pdc_objs.push_back(obj);
      m_pdc_regs.push_back(lreg);
      m_pdc_regs.push_back(rreg);
      m_rd_bufs.push_back(buf);
      aio_bytes += n * sizeof(float_sw4);
    }
  }
  PDCregion_transfer_start_all(m_pdc_xfer.data(), (int)m_pdc_xfer.size());
  m_rd_prefetched = true;
  aio_rd_overlapped = overlapped;
  aio_t_rd_issue = MPI_Wtime() - t0;
}

//-----------------------------------------------------------------------
// Time step of the restart checkpoint (tag on its first object), needed before the read.
float_sw4 CheckPoint::getDt_pdc() {
  init_pdc();
  int myrank;
  MPI_Comm_rank(MPI_COMM_WORLD, &myrank);
  pdcid_t obj = m_rd_prefetched ? m_pdc_objs[0] : 0;
  if (!m_rd_prefetched) {
    std::string oname = mRestartFile + "/" + field_names(0, 0)[0];
    obj = PDCobj_open_coll(oname.c_str(), m_pdc_id, MPI_COMM_WORLD);
    CHECK_INPUT(obj > 0, "getDt_pdc: PDCobj_open_coll failed: " << oname);
  }
  double dt = 0;
  if (myrank == 0) read_tag(obj, "dt", &dt, sizeof(dt));
  MPI_Bcast(&dt, 1, MPI_DOUBLE, 0, MPI_COMM_WORLD);
  if (!m_rd_prefetched) PDCobj_close(obj);
  return (float_sw4)dt;
}

//-----------------------------------------------------------------------
void CheckPoint::read_checkpoint_pdc(float_sw4& a_time, int& a_cycle,
                                     std::vector<Sarray>& a_Um,
                                     std::vector<Sarray>& a_U,
                                     std::vector<Sarray*>& a_AlphaVEm,
                                     std::vector<Sarray*>& a_AlphaVE) {
  if (!m_rd_prefetched) prefetch_restart_pdc(false);
  double tw = MPI_Wtime();
  PDCregion_transfer_wait_all(m_pdc_xfer.data(), (int)m_pdc_xfer.size());
  aio_t_rd_wait = MPI_Wtime() - tw;
  // header tags from <file>/Um0 (first object)
  double t = 0;
  int cyc = 0;
  read_tag(m_pdc_objs[0], "time", &t, sizeof(t));
  read_tag(m_pdc_objs[0], "cycle", &cyc, sizeof(cyc));
  a_time = (float_sw4)t;
  a_cycle = cyc;
  double td = MPI_Wtime();
  scatter_restart(a_Um, a_U, a_AlphaVEm, a_AlphaVE);  // frees m_rd_bufs
  aio_t_rd_datamove = MPI_Wtime() - td;
  for (auto x : m_pdc_xfer) PDCregion_transfer_close(x);
  for (auto r : m_pdc_regs) PDCregion_close(r);
  for (auto o : m_pdc_objs) PDCobj_close(o);
  m_pdc_xfer.clear();
  m_pdc_regs.clear();
  m_pdc_objs.clear();
  m_rd_prefetched = false;
}

//-----------------------------------------------------------------------
void CheckPoint::close_pdc() {
  finalize_pdc();
  // No final flush here, as in src/io_pdc.c: the servers write the checkpoints
  // to storage (and fsync) when close_server shuts them down, and
  // close_server's "total close time" is PDC's final write time
  // (close_server is the final flush (Noah, Dec 19)).
  if (m_pdc_cont > 0) PDCcont_close(m_pdc_cont);
  if (m_pdc_id > 0) PDCclose(m_pdc_id);
  m_pdc_cont = m_pdc_id = 0;
}
#endif  // USE_PDC
