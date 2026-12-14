# QE DFT SAVEs in HDF5 and Si_bulk/DFT rebuild — progress

## Context

QE SAVEs used by the tests must be in HDF5 format. The QE 7.5 module used for the legacy import
(`quantum-espresso/7.5--openmpi-5.0.8--gcc-14.3.0-qd52igf`) has no HDF5 and wrote `.dat` files
(`wfc*.dat`, `charge-density.dat`). Abinit 10.4.7 WFK files are already NetCDF-4 (HDF5).

Si_bulk/GW and Si_bulk/GW-RUNTIME had their own tarball (`.dat`, QE 7.5): a DFT different from
Si_bulk/DFT (LDA vbc, 15 Ry, shifted 4x4x4 grid: 10 IBZ / 256 BZ k points, 32 bands). Their Yambo
inputs are tied to the unshifted 8-point grid with Gamma (QP_krange 1|8, QpntsR 1|8, Gamma
degeneracies), 10 bands and VXCRLvcs of the 80 Ry density. Decision (with the user): keep the GW
inputs, rebuild Si_bulk/DFT as the GW DFT, make GW and GW-RUNTIME `requires = "DFT"`.

## 2026-12-03

- QE with HDF5: `module load spack/1.1` +
  `quantum-espresso/7.5--openmpi-5.0.8--gcc-14.3.0-hdf5-s2riudn` (`pw.x` linked to
  `libhdf5*.so.310`). Runs in `<WORK>/QE_hdf5/<system>_<type>`, 4 MPI tasks.
- Backups: old Si_bulk/DFT files in `<WORK>/backup/20261203_Si_bulk_DFT_lda_shifted`, old cache
  tarballs in `<WORK>/backup/20261203_cache_tarballs_dat`, the GW tarball XML and `Si.upf` in
  `<WORK>/backup/20261203_Si_bulk_GW_tarball_dft`.
- Si_bulk/DFT: new `scf.in`/`nscf.in` from the `<input>` section of the GW tarball XML (ONCV PBE
  PseudoDojo `Si.upf` copied from the tarball SAVE, 20/80 Ry, `celldm(1) = 10.3346008116` with
  `CELL_PARAMETERS alat` +-0.5, atoms in bohr, unshifted 4x4x4, `force_symmorphic`, prefix `si`,
  conv_thr 1e-12 Ry, nscf 10 bands). With `CELL_PARAMETERS bohr` QE takes alat = |a1| = 7.3077
  bohr and the k points in the XML change units, hence `celldm(1)`. Same 8 k points as the
  tarball, eigenvalues within 2.8e-5 eV. `set` removed (now required by Si_bulk/GW).
- Si_bulk/GW, GW-RUNTIME: `requires = "DFT"`, no tarball, no `00_p2y`/`01_init`,
  `dependencies = []`. Their p2y/init references (identical in the two workflows, except the Y5
  `kb_pp` of GW-RUNTIME) moved to Si_bulk/DFT; the old LDA ones removed.
- Rebuilt in HDF5 from the committed inputs: CH4/DFT-Symmetric, -Symmetric_b3lyp, -Distorted_A,
  -Distorted_A_fcc, -Distorted_B, SiH4/DFT, hBN_2D/DFT (pseudopotentials now in the workflow,
  `pseudo_dir = './'`). Eigenvalues identical to the `.dat` SAVEs (<1e-11 eV). New sha256 in
  `tests.toml`, new `scf.out`/`nscf.out` committed.
- Not rebuilt: GaAs001-c4x4 and hBN NONDIAGCELL (`.dat` runs in `<WORK>/QE`, not workflows of
  the repository).

### Validation (Yambo 5.3.0 and Yambo 6 r23880 develop, 1x1, `OPENBLAS_CORETYPE=Haswell`)

First run (`hdf5_dft_y5`, `hdf5_dft_y6`) with the old references:

- OK: SiH4/DFT and WORKFLOW, hBN_2D/DFT, hBN_2D/GW (Y5), CH4 DFT-*, CH4 Distorted_* (Y5).
- Si_bulk/DFT: `ns.wf_fragments_1_1` (arbitrary wavefunction phases). Regenerated, Y5 and Y6.
- Si_bulk/GW: HF unchanged; COHSEX, PPA, RIM+PPA, finite T, GF and FF fail on degenerate states
  only. The diagonal self-energy of a degenerate multiplet depends on the wavefunction gauge,
  the multiplet sum does not (COHSEX k7 bands 5-6: -0.481/-0.386 eV before, -0.434/-0.434 now).
  Regenerated the failing Y5 (11) and Y6 (13) references.
- CH4/Symmetric, Symmetric_b3lyp (Y5): `04_TDDFT_func_der` ALDA spectra, peaks within ~1%,
  failing only near zero crossings; independent-particle columns identical. With the old `.dat`
  tarballs they pass (`olddat_y5`), so the change comes from the new SAVE. Regenerated.
- hBN_2D/GW (Y6): 8 failures, ~0.02 eV on E. Also 9 failures with the old `.dat` tarball
  (`olddat_y6`): not caused by the HDF5 SAVE. Its Y6 references come from the `vxc-grid-rr`
  branch (see its header). Open, like He/GW and PA_chain/GW on r23880.

Second run (`verify_hdf5_y5`, `verify_hdf5_y6`): Si_bulk/DFT, Si_bulk/GW (Y5 40, Y6 43 passed),
CH4/Symmetric (59) and Symmetric_b3lyp (50) all OK.

### Si_bulk/GW-RUNTIME (Y5 NaN)

Run with 4-core slots (`verify_rt_y5`, `verify_rt_y6`, `nprocs = 4` in `config.toml`). Besides
the same degenerate-state differences as Si_bulk/GW (its references are its own copies, not yet
regenerated), Yambo 5.3.0 gave NaN in every QP energy of `04_ppa_base` (2 tasks), hence
`04_ppa_noio` and `04_ppa_reuse`. With the old `.dat` tarball the workflow passes (76/76,
`olddat_rt_y5`).

Reproduced in `<WORK>/nan-debug/rt_hdf5` (04_ppa_base, 2 tasks): NaN with
`OPENBLAS_CORETYPE=Haswell`; none with SandyBridge, without the variable, with 2 threads, or with
1 task (all within 1e-4 eV of each other). With SandyBridge the whole workflow moves the NaN to
`04_ppa_qp` (`verify_rt_y5_sandy`).

Cause: `src/qp/QP_ppa_cohsex.F` (lines 356-363 in 5.3; same code in 5.4 and in Yambo 6) sets the
pole of each element to `sqrt(X(0)/X(iwp) - 1)`, using the default pole when
`real(X(0)/X(iwp)) <= 1`. Some q = Gamma wings X(G, G'=1) vanish by symmetry and hold only noise
(~1e-8, single precision); in some runs one of them is exactly 0 in X(iwp). 0/0 is NaN, which
fails the `<= 1` test, and the NaN pole reaches every state through q = Gamma. Every NaN run
checked has such an exact zero (G = 17 in `04_ppa_base`, G = 24 in `04_ppa_qp`, and G = 17 in all
the NaN runs of the 2026-12-02 OpenBLAS tests in `<WORK>/nan-debug`); no NaN-free run has one.
The OpenBLAS kernel only changes the rounding: the earlier "OpenBLAS bug" reading in
`docs/platforms.md` is corrected. A fix belongs in Yambo: treat `X(iwp) == 0` (or a non-finite
ratio) like the `<= 1` case.

Decision (user, 2026-12-03): Si_bulk/GW-RUNTIME removed. Its runtime variants (MPI task count,
parallel distribution, I/O and database reuse) are no longer tested; its references were never
regenerated for the HDF5 SAVE.

### To do

- Upload to `https://media.yambo-code.eu/robots/databases/y6` (same names, new sha256; the old
  files on the server no longer match): `Si_bulk_DFT`, `SiH4_DFT`, `hBN_2D_DFT`,
  `CH4_DFT-Symmetric`, `CH4_DFT-Symmetric_b3lyp`, `CH4_DFT-Distorted_A`,
  `CH4_DFT-Distorted_A_fcc`, `CH4_DFT-Distorted_B`. `Si_bulk_GW` and `Si_bulk_GW-RUNTIME` are no
  longer used.

## 2026-12-03 — Al_bulk/GW-OPTICS and PA_chain/GW-OPTICS from their DFT

Both had their own legacy SAVE tarball (`databases/tests`, p2y revision 14047). Compared with the
SAVE of Al_bulk/DFT and PA_chain/DFT (p2y 5.3.0): same bands (20, 25), k points (8, 6), G
vectors, wavefunction components and symmetries; eigenvalues within 0.004 meV for Al except the
two highest bands (6.6, 7.4 meV), within 0.9 meV for PA_chain. The `01_init` inputs are identical.

- Both now `requires = "DFT"`: no tarball, no `01_init` (and its references), `dependencies = []`;
  the tracked `SAVE/.empty` and `SAVE_converted/.empty` placeholders removed (the copy of the DFT
  SAVE fails on an existing `SAVE/`).
- PA_chain/GW-OPTICS/DFT (legacy inputs, `scf.in` actually a Yambo log): removed; its
  `scf.out_REFERENCE`/`nscf.out_REFERENCE` moved to PA_chain/DFT.
- Al_bulk/GW-OPTICS: every reference passes unchanged. PA_chain/GW-OPTICS: 5 references
  regenerated (QP_Z of 03_QP_PPA_terminator, one Z ~ 1e-3 moved by 10%; 04_BSE and 04_BSE_ws
  alpha, 2 of 100 points off by ~13%).
- Al_bulk/ELPH keeps its tarball (it needs the `ndb.elph_gkkp` phonon databases).
- Yambo 5.3.0, 1x1 (`gwoptics_verify_y5`): Al_bulk DFT 9, GW 19, GW-OPTICS 25, ELPH 14;
  PA_chain DFT 9, GW 19, GW-OPTICS 88 passed. The `Al_bulk_GW-OPTICS` and `PA_chain_GW-OPTICS`
  tarballs are no longer used.

## 2026-12-03 — Al_bulk/ELPH SAVE rebuild attempt (on hold)

Recipe: the legacy inputs in `Al_bulk/ELPH/DFTP` (scf 8x8x8 shifted; `ph.x`
`electron_phonon='dvscf'` on the 8 IBZ q of 4x4x4; nscf 4x4x4, 20 bands; `ph.x`
`electron_phonon='yambo'`) run with the HDF5 QE 7.5, then the sequence of the legacy
`Si_bulk/RT/DFT/generate_GKKP_DBs/generate_DBs.sh`: `p2y`, `yambo_ph` setup, `ypp_ph` with
`gkkp` and `DBsPATH= "."` (the `s.dbph_*` files must sit next to `SAVE`: an absolute
`DBsPATH` finds nothing). Files in `<WORK>/QE_hdf5/Al_bulk_ELPH` (`run/`, `yambo/`,
`Al_bulk_ELPH.tar.gz`).

- `ndb.elph_gkkp` matches the legacy one: same layout (3 modes, 8 q not expanded, 64 k, 20
  bands), phonon frequencies within 0.03 cm-1, sum |g|^2 per k within 2e-4, E(k+q) within
  0.006 meV for every q except Gamma.
- At q = Gamma the new E(k+q) is 20-70 meV away from the nscf eigenvalues (band 1 excepted); in
  the legacy database it equals them. The legacy `ns.db1` is itself ~6 meV off its own gkkp
  energies.
- ELPH test (Yambo 5.3.0): 10 passed, 4 failed (`02_QP`, `05_QP` `.qp` and `ndb.QP`); most E-Eo
  within ~1 meV, Gamma band 5 -4.7 -> -39.5 meV, a few states near E_F 5-12 meV; QP_Z unstable.

On hold: the user is asking a colleague whether the q = Gamma E(k+q) of `ph.x` 7.5 is expected.
The legacy `Al_bulk_ELPH.tar.gz` stays in use.
