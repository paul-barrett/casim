! =============================================================================
! test_raut.F90   (T4.5a: process-routine fixture spike)
!
! Calls the cloud-to-rain autoconversion routine `raut` (src/autoconversion.F90)
! directly, outside the driver, using only the public state of the library:
! option 22222, aerosol_option 0, nxy_inner = 1, one call, four levels,
! dt = 10 s, rho = 1 kg/m3 (KK2000 branch, l_kk00 = .true.).
!
!   level 1  cf=1,   ql=1e-3,  nl=1e8   no cap applies
!   level 2  cf=1,   ql=1e-3,  nl=1e5   dmass cap 0.25*qc/dt and dnumber2<=dnumber1
!   level 3  cf=1,   ql=1e-10, nl=1e8   below ql_small: no tendency
!   level 4  cf=0.5, ql=5e-4,  nl=5e7   level-1 in-cloud state: rates = 0.5*level 1
!
! Assertions (expected values: gen_expected_raut.py, Python stdlib):
!   raut Ln <field> f32-replica   independent (closed form, Python), literals
!                                 rounded to float32 as the compiler does, rtol 1e-10
!   raut Ln <field> exact-decimal independent (closed form, Python), decimal
!                                 constants, rtol 1e-6 (acceptance level of the plan)
!   raut L3 <field> zero          independent (closed form): untouched, exact 0
!   raut L4 <field> = 0.5*L1      independent (identity), rtol 1e-14
!   raut other processes zero     independent (closed form): nothing else written
!
! Regenerate the expected values (c_x is printed by this program):
!   python3 gen_expected_raut.py <cx> --lib-dnumber2 <level-1 nr>
! =============================================================================
program test_raut
  use variable_precision, only: wp
  use test_utils, only: check_close, check_true, test_summary
  use casim_parent_mod, only: casim_parent, parent_monc
  use mphys_switches, only: set_mphys_switches, i_ql, i_qr, i_nl, i_nr, i_cfl, &
       l_kk00, l_prf_cfrac, l_2mc, l_2mr, l_preventsmall, l_aaut, l_process,   &
       rain_params, cloud_params, hydro_complexity, ntotalq
  use mphys_parameters, only: nxy_inner, nq
  use initialize, only: mphys_init, mphys_finalise
  use passive_fields, only: rho
  use process_routines, only: process_rate, allocate_procs, i_praut
  use thresholds, only: ql_small, nl_small, qr_small, cfliq_small
  use autoconversion, only: raut

  implicit none

  integer, parameter :: nlev = 4
  real(wp), parameter :: dt = 10.0_wp
  real(wp), parameter :: rtol32 = 1.0e-10_wp, rtol_exact = 1.0e-6_wp, rtol_id = 1.0e-14_wp

  ! --- pasted from gen_expected_raut.py ---
  real(wp), parameter :: cx_gen = 522.0279937982559_wp
  real(wp), parameter :: f32_dmass(4) = [ 1.3814455092436313e-08_wp, 2.5e-05_wp, 0.0_wp, 6.907227546218157e-09_wp ]
  real(wp), parameter :: f32_dnumber1(4) = [ 1381.4455092436312_wp, 2500.0_wp, 0.0_wp, 690.7227546218156_wp ]
  real(wp), parameter :: f32_dnumber2(4) = [ 52.926114344516606_wp, 2500.0_wp, 0.0_wp, 26.463057172258303_wp ]
  real(wp), parameter :: ex_dmass(4) = [ 1.381445539579016e-08_wp, 2.5e-05_wp, 0.0_wp, 6.90722769789508e-09_wp ]
  real(wp), parameter :: ex_dnumber1(4) = [ 1381.445539579016_wp, 2500.0_wp, 0.0_wp, 690.722769789508_wp ]
  real(wp), parameter :: ex_dnumber2(4) = [ 52.92610955698641_wp, 2500.0_wp, 0.0_wp, 26.463054778493206_wp ]
  ! ----------------------------------------

  real(wp), parameter :: cf_in(nlev) = [1.0_wp, 1.0_wp, 1.0_wp, 0.5_wp]
  real(wp), parameter :: ql_in(nlev) = [1.0e-3_wp, 1.0e-3_wp, 1.0e-10_wp, 5.0e-4_wp]
  real(wp), parameter :: nl_in(nlev) = [1.0e8_wp, 1.0e5_wp, 1.0e8_wp, 5.0e7_wp]

  real(wp), allocatable :: qfields(:,:), cffields(:,:)
  real(wp) :: aerofields(1,1)
  type(process_rate), allocatable, target :: procs(:,:,:)
  type(process_rate), target :: aerosol_procs(1,1)  ! column_data left unallocated
  integer :: nprocs, k, ip, iq, qidx(4)
  logical :: others_zero
  character(len=40) :: tag

  ! Initialisation order of the driver (offline/driver/casim_column_driver.F90).
  casim_parent = parent_monc
  call set_mphys_switches(22222, 0)
  nxy_inner = 1
  call mphys_init(1, 1, 1, 1, 1, nlev, is_in=1, ie_in=1, js_in=1, je_in=1, &
       ks_in=1, ke_in=nlev, l_tendency=.false.)

  nprocs = hydro_complexity%nprocesses
  allocate(qfields(nlev, nq), cffields(nlev, 5))
  allocate(procs(ntotalq, nprocs, 1))
  call allocate_procs(1, procs, nlev, nprocs, ntotalq)
  qfields = 0.0_wp
  cffields = 0.0_wp
  aerofields = 0.0_wp
  rho(:,1) = 1.0_wp
  qfields(:, i_ql) = ql_in
  qfields(:, i_nl) = nl_in
  cffields(:, i_cfl) = cf_in

  write(*, '(A,2L2,A,2L2,A,L2)') 'l_prf_cfrac, l_kk00 =', l_prf_cfrac, l_kk00, &
       '  l_2mc, l_2mr =', l_2mc, l_2mr, '  l_preventsmall =', l_preventsmall
  write(*, '(A,2L2,A,2L2)') 'cloud%l_2m, rain%l_2m =', cloud_params%l_2m, rain_params%l_2m, &
       '  l_aaut, l_process =', l_aaut, l_process
  write(*, '(A,4I4,A,2I4)') 'i_ql, i_qr, i_nl, i_nr =', i_ql, i_qr, i_nl, i_nr, &
       '  nq, ntotalq =', nq, ntotalq
  write(*, '(A,I0,A,I0)') 'i_praut%id = ', i_praut%id, '  nprocs = ', nprocs
  write(*, '(A,4ES24.16)') 'ql_small, nl_small, qr_small, cfliq_small =', &
       ql_small, nl_small, qr_small, cfliq_small
  write(*, '(A,ES24.16)') 'rain_params%c_x =', rain_params%c_x
  write(*, '(A,ES24.16)') 'cx_gen          =', cx_gen

  ! The expected values were generated for this c_x (library value, see header).
  call rel('rain_params%c_x equals generator c_x', rain_params%c_x, cx_gen, 0.0_wp)

  call raut(1, dt, qfields, cffields, aerofields, procs(:,:,1), aerosol_procs)

  write(*, '(A,ES24.16)') 'level-1 nr (use as --lib-dnumber2) =', procs(i_nr, i_praut%id, 1)%column_data(1)

  do k = 1, nlev
    write(tag, '(A,I0)') 'raut L', k
    call rel(trim(tag)//' ql f32-replica', procs(i_ql, i_praut%id, 1)%column_data(k), -f32_dmass(k), rtol32)
    call rel(trim(tag)//' qr f32-replica', procs(i_qr, i_praut%id, 1)%column_data(k), f32_dmass(k), rtol32)
    call rel(trim(tag)//' nl f32-replica', procs(i_nl, i_praut%id, 1)%column_data(k), -f32_dnumber1(k), rtol32)
    call rel(trim(tag)//' nr f32-replica', procs(i_nr, i_praut%id, 1)%column_data(k), f32_dnumber2(k), rtol32)
    call rel(trim(tag)//' ql exact-decimal', procs(i_ql, i_praut%id, 1)%column_data(k), -ex_dmass(k), rtol_exact)
    call rel(trim(tag)//' qr exact-decimal', procs(i_qr, i_praut%id, 1)%column_data(k), ex_dmass(k), rtol_exact)
    call rel(trim(tag)//' nl exact-decimal', procs(i_nl, i_praut%id, 1)%column_data(k), -ex_dnumber1(k), rtol_exact)
    call rel(trim(tag)//' nr exact-decimal', procs(i_nr, i_praut%id, 1)%column_data(k), ex_dnumber2(k), rtol_exact)
  end do

  call rel('raut L3 ql zero', procs(i_ql, i_praut%id, 1)%column_data(3), 0.0_wp, 0.0_wp)
  call rel('raut L3 qr zero', procs(i_qr, i_praut%id, 1)%column_data(3), 0.0_wp, 0.0_wp)
  call rel('raut L3 nl zero', procs(i_nl, i_praut%id, 1)%column_data(3), 0.0_wp, 0.0_wp)
  call rel('raut L3 nr zero', procs(i_nr, i_praut%id, 1)%column_data(3), 0.0_wp, 0.0_wp)

  qidx = [i_ql, i_qr, i_nl, i_nr]
  do iq = 1, 4
    ip = qidx(iq)
    write(tag, '(A,I0)') 'raut L4 = 0.5*L1 q', ip
    call rel(trim(tag), procs(ip, i_praut%id, 1)%column_data(4), &
         0.5_wp*procs(ip, i_praut%id, 1)%column_data(1), rtol_id)
  end do

  ! Every entry of every other process, and the other fields of praut, stay zero.
  others_zero = .true.
  do ip = 1, nprocs
    do iq = 1, ntotalq
      if (ip == i_praut%id .and. any(iq == [i_ql, i_qr, i_nl, i_nr])) cycle
      if (any(procs(iq, ip, 1)%column_data /= 0.0_wp)) others_zero = .false.
    end do
  end do
  call check_true('raut other processes and fields zero', others_zero)

  call mphys_finalise()
  call test_summary()

contains

  ! Relative comparison on top of the shared absolute-tolerance check.
  subroutine rel(name, actual, expected, rtol)
    character(len=*), intent(in) :: name
    real(wp), intent(in) :: actual, expected, rtol
    call check_close(name, actual, expected, rtol*abs(expected))
  end subroutine rel

end program test_raut
