! Offline single-column driver for CASIM (shipway_microphysics).
!
! Usage: casim_column_driver INPUT_FILE OUTPUT_DIR
!
! One process runs one configuration (CASIM keeps one-shot global state:
! set_mphys_switches ignores a second call, mphys_init cannot be repeated).
! Used as a template: casim-paulfield2024/column_model/casim_column_model.F90
! (call sequence and diagnostics list only; the profile comes from the input).
program casim_column_driver
  use, intrinsic :: ieee_arithmetic, only: ieee_is_finite
  use variable_precision, only: wp
  use casim_parent_mod, only: casim_parent, parent_monc
  use mphys_switches, only: set_mphys_switches
  use mphys_parameters, only: nxy_inner
  use initialize, only: mphys_init, mphys_finalise
  use micro_main, only: shipway_microphysics
  use generic_diagnostic_variables, only: casdiags, allocate_diagnostic_space, &
       deallocate_diagnostic_space
  use column_state_mod, only: column_state_t, map_q, nq_micro
  use column_input_mod, only: run_config_t, fail, warn, read_run_config, read_profile, &
       apply_overrides, warn_hydrometeors
  use column_output_mod, only: output_open, output_write_step, output_close
  implicit none

  character(len=1024) :: input_file, outdir, argv0
  type(run_config_t) :: cfg
  type(column_state_t) :: st
  integer :: nz, n, nbad
  real(wp) :: fac

  ! Arrays in the (k,i,j) layout expected by shipway_microphysics (i=j=1).
  real(wp), allocatable :: qv(:,:,:), theta(:,:,:), q(:,:,:,:)
  real(wp), allocatable :: dqv(:,:,:), dth(:,:,:), dq(:,:,:,:), da(:,:,:,:)
  real(wp), allocatable :: azero(:,:,:)       ! a1..a20 and tke (all zero, unused)
  real(wp), allocatable :: exner(:,:,:), pressure(:,:,:), rho(:,:,:), w(:,:,:), dz(:,:,:)
  real(wp), allocatable :: cfl(:,:,:), cfi(:,:,:), cfs(:,:,:), cfr(:,:,:), cfg3(:,:,:)

  if (command_argument_count() /= 2) then
    write(*, '(A)') 'Usage: casim_column_driver INPUT_FILE OUTPUT_DIR'
    stop 2
  end if
  call get_command_argument(0, argv0)
  call get_command_argument(1, input_file)
  call get_command_argument(2, outdir)

  ! 1. Read and validate the input (nothing of CASIM is touched yet).
  call read_run_config(trim(input_file), cfg)
  call read_profile(trim(input_file), cfg, st)
  nz = cfg%nz

  ! 2. Initialisation order (report 2.4):
  !    casim_parent -> set_mphys_switches -> module-variable overrides ->
  !    casdiags flags -> allocate_diagnostic_space -> nxy_inner -> mphys_init.
  casim_parent = parent_monc
  call set_mphys_switches(cfg%option, cfg%aerosol_option)
  ! Overrides must follow set_mphys_switches (see column_input_mod).
  call apply_overrides(trim(input_file), cfg)
  call warn_hydrometeors(st)
  call set_diagnostic_flags(cfg%l_radar, cfg%l_hail)
  call allocate_diagnostic_space(1, 1, 1, 1, 1, nz)
  ! nxy_inner sizes automatic arrays and the radar/hail diagnostics are only
  ! valid for one column per batch (report R2/R14, plan A2).
  nxy_inner = 1
  call mphys_init(1, 1, 1, 1, 1, nz,                                     &
       is_in=1, ie_in=1, js_in=1, je_in=1, ks_in=1, ke_in=nz,            &
       l_tendency=cfg%l_tendency)

  allocate(qv(nz,1,1), theta(nz,1,1), q(nz,1,1,nq_micro))
  allocate(dqv(nz,1,1), dth(nz,1,1), dq(nz,1,1,nq_micro), da(nz,1,1,17))
  allocate(azero(nz,1,1))
  allocate(exner(nz,1,1), pressure(nz,1,1), rho(nz,1,1), w(nz,1,1), dz(nz,1,1))
  allocate(cfl(nz,1,1), cfi(nz,1,1), cfs(nz,1,1), cfr(nz,1,1), cfg3(nz,1,1))
  azero = 0.0_wp
  exner(:,1,1) = st%exner; pressure(:,1,1) = st%pressure; rho(:,1,1) = st%rho
  w(:,1,1) = st%w; dz(:,1,1) = st%dz
  cfl(:,1,1) = st%cf_liq; cfi(:,1,1) = st%cf_ice; cfs(:,1,1) = st%cf_snow
  cfr(:,1,1) = st%cf_rain; cfg3(:,1,1) = st%cf_graup

  call output_open(trim(outdir), st, cfg%l_radar, cfg%l_hail)
  call write_run_info()
  call output_write_step(0.0_wp, st, .false.)

  ! 3. Time loop. Tendency inputs are zeroed before every call (no external
  !    forcing). l_tendency=.false.: dq* are increments over dt;
  !    l_tendency=.true.: dq* are tendencies, so the increment is dt*dq*.
  fac = 1.0_wp
  if (cfg%l_tendency) fac = cfg%dt
  nbad = 0
  do n = 1, cfg%nsteps
    call map_q(st, qv, theta, q, .true.)
    dqv = 0.0_wp; dth = 0.0_wp; dq = 0.0_wp; da = 0.0_wp

    call shipway_microphysics(1, 1, 1, 1, 1, nz, cfg%dt,                  &
         qv, q(:,:,:,1), q(:,:,:,2), q(:,:,:,3), q(:,:,:,4), q(:,:,:,5),  &
         q(:,:,:,6), q(:,:,:,7), q(:,:,:,8), q(:,:,:,9), q(:,:,:,10),     &
         q(:,:,:,11), q(:,:,:,12), q(:,:,:,13),                           &
         theta, azero, azero, azero, azero, azero, azero, azero, azero,   &
         azero, azero, azero, azero, azero, azero, azero, azero, azero,   &
         azero, azero, azero,                                             &
         exner, pressure, rho, w, azero, dz,                              &
         cfl, cfi, cfs, cfr, cfg3,                                        &
         dqv, dq(:,:,:,1), dq(:,:,:,2), dq(:,:,:,3), dq(:,:,:,4),         &
         dq(:,:,:,5), dq(:,:,:,6), dq(:,:,:,7), dq(:,:,:,8),              &
         dq(:,:,:,9), dq(:,:,:,10), dq(:,:,:,11), dq(:,:,:,12),           &
         dq(:,:,:,13), dth,                                               &
         da(:,:,:,1), da(:,:,:,2), da(:,:,:,3), da(:,:,:,4), da(:,:,:,5), &
         da(:,:,:,6), da(:,:,:,7), da(:,:,:,8), da(:,:,:,9), da(:,:,:,10),&
         da(:,:,:,11), da(:,:,:,12), da(:,:,:,13), da(:,:,:,14),          &
         da(:,:,:,15), da(:,:,:,16), da(:,:,:,17),                        &
         is_in=1, ie_in=1, js_in=1, je_in=1)

    qv = qv + fac*dqv
    theta = theta + fac*dth
    q = q + fac*dq
    call map_q(st, qv, theta, q, .false.)

    if (.not. (all(ieee_is_finite(qv)) .and. all(ieee_is_finite(theta)) .and. &
               all(ieee_is_finite(q)))) then
      nbad = nbad + 1
      if (nbad == 1) call warn('non-finite prognostic value first seen at step ' &
           //trim(itoa(n)))
    end if
    call output_write_step(real(n, wp)*cfg%dt, st, .true.)
  end do

  call output_close()
  call mphys_finalise()
  call deallocate_diagnostic_space()
  write(*, '(A,I0,A,ES12.4,A,A)') 'CASIM column driver: ', cfg%nsteps, ' steps of ', &
       cfg%dt, ' s written to ', trim(outdir)
  if (nbad > 0) write(*, '(A,I0,A)') 'WARNING: non-finite prognostics in ', nbad, ' step(s)'

contains

  function itoa(i) result(s)
    integer, intent(in) :: i
    character(len=16) :: s
    write(s, '(I0)') i
  end function itoa

  function ltoa(l) result(s)
    logical, intent(in) :: l
    character(len=7) :: s
    s = merge('.true. ', '.false.', l)
  end function ltoa

  ! Same diagnostics as the REF column model. The aerosol STASH diagnostics
  ! (l_aact_*, l_aaut, l_asedr_*, l_dnuc_*, ...) are deliberately NOT enabled:
  ! REF documents a SIGSEGV with aerosol_option=0 (gather_process_diagnostics
  ! indexes aerosol_procs(:,0,:)).
  subroutine set_diagnostic_flags(l_radar, l_hail)
    logical, intent(in) :: l_radar, l_hail
    casdiags % l_surface_rain  = .true.
    casdiags % l_surface_snow  = .true.
    casdiags % l_surface_graup = .true.
    casdiags % l_rainfall_3d   = .true.
    casdiags % l_snowfall_3d   = .true.
    casdiags % l_snowonly_3d   = .true.
    casdiags % l_graupfall_3d  = .true.
    casdiags % l_dth = .true.
    casdiags % l_dqv = .true.
    casdiags % l_dqc = .true.
    casdiags % l_dqr = .true.
    casdiags % l_dqi = .true.
    casdiags % l_dqs = .true.
    casdiags % l_dqg = .true.
    casdiags % l_lwp = .true.
    casdiags % l_rwp = .true.
    casdiags % l_iwp = .true.
    casdiags % l_swp = .true.
    casdiags % l_gwp = .true.
    casdiags % l_surface_cloud = .true.
    casdiags % l_radar = l_radar
    casdiags % l_hail = l_hail
    casdiags % l_phomc = .true.
    casdiags % l_pinuc = .true.
    casdiags % l_pidep = .true.
    casdiags % l_psdep = .true.
    casdiags % l_piacw = .true.
    casdiags % l_psacw = .true.
    casdiags % l_psacr = .true.
    casdiags % l_pisub = .true.
    casdiags % l_pssub = .true.
    casdiags % l_pimlt = .true.
    casdiags % l_psmlt = .true.
    casdiags % l_psaut = .true.
    casdiags % l_psaci = .true.
    casdiags % l_praut = .true.
    casdiags % l_pracw = .true.
    casdiags % l_prevp = .true.
    casdiags % l_pgacw = .true.
    casdiags % l_pgacs = .true.
    casdiags % l_pgmlt = .true.
    casdiags % l_pgsub = .true.
    casdiags % l_psedi = .true.
    casdiags % l_pseds = .true.
    casdiags % l_psedr = .true.
    casdiags % l_psedg = .true.
    casdiags % l_psedl = .true.
    casdiags % l_pcond = .true.
    casdiags % l_phomr = .true.
    casdiags % l_nhomc = .true.
    casdiags % l_nhomr = .true.
    casdiags % l_nihal = .true.
    casdiags % l_ninuc = .true.
    casdiags % l_nsedi = .true.
    casdiags % l_nseds = .true.
    casdiags % l_nsedg = .true.
    casdiags % l_nraut = .true.
    casdiags % l_nsedl = .true.
    casdiags % l_nracw = .true.
    casdiags % l_nracr = .true.
    casdiags % l_nsedr = .true.
    casdiags % l_nrevp = .true.
    casdiags % l_nisub = .true.
    casdiags % l_nssub = .true.
    casdiags % l_nsaut = .true.
    casdiags % l_nsaci = .true.
    casdiags % l_ngacs = .true.
    casdiags % l_ngsub = .true.
    casdiags % l_niacw = .true.
    casdiags % l_nsacw = .true.
    casdiags % l_nsacr = .true.
    casdiags % l_nimlt = .true.
    casdiags % l_nsmlt = .true.
    casdiags % l_ngacw = .true.
    casdiags % l_ngmlt = .true.
    casdiags % l_pihal = .true.
    casdiags % l_praci_g = .true.
    casdiags % l_praci_r = .true.
    casdiags % l_praci_i = .true.
    casdiags % l_nraci_g = .true.
    casdiags % l_nraci_r = .true.
    casdiags % l_nraci_i = .true.
    casdiags % l_pidps = .true.
    casdiags % l_nidps = .true.
    casdiags % l_pgaci = .true.
    casdiags % l_ngaci = .true.
    casdiags % l_niics_s = .true.
    casdiags % l_niics_i = .true.
    casdiags % l_precip = .true.
    casdiags % l_mphys_pts = .true.
  end subroutine set_diagnostic_flags

  ! run_info.txt: provenance of this run. It contains the date, so it is the
  ! one file that is not expected to be identical between repeated runs.
  subroutine write_run_info()
    integer :: u, ub, ios, v(8), k
    character(len=2048) :: cmd, line
    character(len=1100) :: infofile
    logical :: found

    call execute_command_line("cp -- '"//trim(input_file)//"' '"//trim(outdir)//"/input.in'")
    open(newunit=u, file=trim(outdir)//'/run_info.txt', status='replace', action='write', iostat=ios)
    if (ios /= 0) call fail('cannot create '//trim(outdir)//'/run_info.txt')
    call date_and_time(values=v)
    call get_command(cmd)
    write(u, '(A)') 'CASIM offline column driver: run information'
    write(u, '(A,I4.4,2("-",I2.2),"T",I2.2,2(":",I2.2),A,SP,I3.2,A)') 'date:          ', &
         v(1), v(2), v(3), v(5), v(6), v(7), ' (UTC offset ', v(4)/60, ' h)'
    write(u, '(A)') 'command_line:  '//trim(cmd)
    write(u, '(A)') 'input_file:    '//trim(input_file)
    write(u, '(A)') 'input_copy:    '//trim(outdir)//'/input.in'
    write(u, '(A)') 'executable:    '//trim(argv0)
    write(u, '(A)') ''
    write(u, '(A)') '--- effective configuration ---'
    write(u, '(A)') 'nz:             '//trim(itoa(cfg%nz))
    write(u, '(A,ES24.16)') 'dt:             ', cfg%dt
    write(u, '(A)') 'nsteps:         '//trim(itoa(cfg%nsteps))
    write(u, '(A)') 'option:         '//trim(itoa(cfg%option))
    write(u, '(A)') 'aerosol_option: '//trim(itoa(cfg%aerosol_option))
    write(u, '(A)') 'l_tendency:     '//ltoa(cfg%l_tendency)
    write(u, '(A)') 'l_radar:        '//ltoa(cfg%l_radar)
    write(u, '(A)') 'l_hail:         '//ltoa(cfg%l_hail)
    write(u, '(A)') 'nxy_inner:      '//trim(itoa(nxy_inner))
    write(u, '(A)') 'casim_parent:   parent_monc'
    write(u, '(A)') 'rho:            '//merge('derived as p/(Rd*T)', 'given in input     ', cfg%rho_derived)
    if (cfg%theta_given) then
      write(u, '(A)') 'T/theta:        theta given; T=theta*exner'
    else
      write(u, '(A)') 'T/theta:        T given; theta=T/exner'
    end if
    write(u, '(A)') 'overrides (applied after set_mphys_switches):'
    do k = 1, size(cfg%override_text)
      write(u, '(A)') '  '//trim(cfg%override_text(k))
    end do
    write(u, '(A)') ''
    infofile = trim(argv0)//'.build_info.txt'
    write(u, '(A)') '--- build information (from '//trim(infofile)//') ---'
    inquire(file=trim(infofile), exist=found)
    if (found) then
      open(newunit=ub, file=trim(infofile), status='old', action='read')
      do
        read(ub, '(A)', iostat=ios) line
        if (ios /= 0) exit
        write(u, '(A)') trim(line)
      end do
      close(ub)
    else
      write(u, '(A)') 'NOT FOUND (run the driver with the path used by build_driver.sh)'
    end if
    close(u)
  end subroutine write_run_info

end program casim_column_driver
