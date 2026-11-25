! Input handling for the offline CASIM column driver: reads one Fortran
! namelist file, validates it and builds the typed column state.
!
! Input file groups (all values at working precision, SI units):
!   &run           nz, dt, nsteps, option, aerosol_option, l_tendency, l_warm,
!                  l_radar, l_hail                      (read BEFORE set_mphys_switches)
!   &overrides     max_step_length, max_sed_length, l_sed, activate_in_cloud
!                  (module variables of mphys_switches, assigned AFTER set_mphys_switches)
!   &profile       dz [m], pressure [Pa], temperature [K] OR theta [K], qv [kg/kg],
!                  w [m/s], optional rho [kg/m3], optional cloud fractions
!                  cf_liq cf_ice cf_snow cf_rain cf_graup (default 1)
!   &hydrometeors  optional q1..q13 (default 0); number mixing ratios per kg.
! Levels are ordered bottom to top. Unknown group or variable names are rejected.
module column_input_mod
  use, intrinsic :: iso_fortran_env, only: error_unit, iostat_end
  use, intrinsic :: ieee_arithmetic, only: ieee_is_finite
  use variable_precision, only: wp
  use column_state_mod, only: column_state_t, allocate_column_state, q_names
  use mphys_constants, only: Rd, cp
  use mphys_switches, only: max_step_length, max_sed_length, l_sed, activate_in_cloud
  implicit none
  private

  public :: run_config_t, fail, warn, read_run_config, read_profile
  public :: apply_overrides, warn_hydrometeors, p_ref

  integer, parameter :: nzmax = 2000
  real(wp), parameter :: unset = -huge(1.0_wp)

  ! Reference pressure for exner (same value as the REF column model's p0).
  real(wp), parameter :: p_ref = 101325.0_wp

  type run_config_t
    integer  :: nz = -1, nsteps = -1
    real(wp) :: dt = -1.0_wp
    integer  :: option = 22222, aerosol_option = 0
    logical  :: l_tendency = .false., l_warm = .false.
    logical  :: l_radar = .true., l_hail = .false.
    character(len=160) :: override_text(4) = ' '
    logical  :: rho_derived = .false.
    logical  :: theta_given = .false.
  end type run_config_t

  ! Namelist storage
  integer  :: nz, nsteps, option, aerosol_option
  real(wp) :: dt
  logical  :: l_tendency, l_warm, l_radar, l_hail
  real(wp) :: dz(nzmax), pressure(nzmax), temperature(nzmax), theta(nzmax)
  real(wp) :: qv(nzmax), w(nzmax), rho(nzmax)
  real(wp) :: cf_liq(nzmax), cf_ice(nzmax), cf_snow(nzmax), cf_rain(nzmax), cf_graup(nzmax)
  real(wp) :: q1(nzmax), q2(nzmax), q3(nzmax), q4(nzmax), q5(nzmax), q6(nzmax)
  real(wp) :: q7(nzmax), q8(nzmax), q9(nzmax), q10(nzmax), q11(nzmax)
  real(wp) :: q12(nzmax), q13(nzmax)

  namelist /run/ nz, dt, nsteps, option, aerosol_option, l_tendency, l_warm, &
       l_radar, l_hail
  namelist /overrides/ max_step_length, max_sed_length, l_sed, activate_in_cloud
  namelist /profile/ dz, pressure, temperature, theta, qv, w, rho, &
       cf_liq, cf_ice, cf_snow, cf_rain, cf_graup
  namelist /hydrometeors/ q1, q2, q3, q4, q5, q6, q7, q8, q9, q10, q11, q12, q13

contains

  subroutine fail(msg)
    character(len=*), intent(in) :: msg
    write(error_unit, '(A)') 'ERROR: '//msg
    stop 1
  end subroutine fail

  subroutine warn(msg)
    character(len=*), intent(in) :: msg
    write(error_unit, '(A)') 'WARNING: '//msg
  end subroutine warn

  function istr(i) result(s)
    integer, intent(in) :: i
    character(len=:), allocatable :: s
    character(len=32) :: buf
    write(buf, '(I0)') i
    s = trim(buf)
  end function istr

  function rstr(x) result(s)
    real(wp), intent(in) :: x
    character(len=:), allocatable :: s
    character(len=40) :: buf
    write(buf, '(ES24.16)') x
    s = trim(adjustl(buf))
  end function rstr

  function lower(s) result(r)
    character(len=*), intent(in) :: s
    character(len=len(s)) :: r
    integer :: i, c
    r = s
    do i = 1, len(s)
      c = iachar(s(i:i))
      if (c >= iachar('A') .and. c <= iachar('Z')) r(i:i) = achar(c + 32)
    end do
  end function lower

  subroutine open_input(file, unit)
    character(len=*), intent(in) :: file
    integer, intent(out) :: unit
    integer :: ios
    character(len=256) :: msg
    open(newunit=unit, file=file, status='old', action='read', iostat=ios, iomsg=msg)
    if (ios /= 0) call fail("cannot open input file '"//trim(file)//"': "//trim(msg))
  end subroutine open_input

  ! Reject namelist groups with unknown names (a misspelt group would
  ! otherwise be silently skipped by the namelist reader).
  subroutine check_groups(unit, file)
    integer, intent(in) :: unit
    character(len=*), intent(in) :: file
    character(len=512) :: line
    character(len=64) :: gname
    integer :: ios, n
    rewind(unit)
    do
      read(unit, '(A)', iostat=ios) line
      if (ios /= 0) exit
      line = adjustl(line)
      if (line(1:1) /= '&') cycle
      n = scan(line(2:), ' ,!'//achar(9))
      if (n == 0) then
        gname = line(2:)
      else
        gname = line(2:n)
      end if
      select case (trim(lower(gname)))
      case ('run', 'overrides', 'profile', 'hydrometeors', 'end')
      case default
        call fail("unknown namelist group '&"//trim(gname)//"' in "//trim(file)// &
             "; allowed groups: run, overrides, profile, hydrometeors")
      end select
    end do
  end subroutine check_groups

  subroutine read_run_config(file, cfg)
    character(len=*), intent(in) :: file
    type(run_config_t), intent(out) :: cfg
    integer :: unit, ios
    character(len=256) :: msg

    call open_input(file, unit)
    call check_groups(unit, file)

    nz = -1; nsteps = -1; dt = -1.0_wp
    option = cfg%option; aerosol_option = cfg%aerosol_option
    l_tendency = cfg%l_tendency; l_warm = cfg%l_warm
    l_radar = cfg%l_radar; l_hail = cfg%l_hail
    rewind(unit)
    read(unit, nml=run, iostat=ios, iomsg=msg)
    if (ios == iostat_end) call fail("input file '"//trim(file)//"' has no &run group")
    if (ios /= 0) call fail("cannot read &run group of '"//trim(file)//"': "//trim(msg))
    close(unit)

    cfg%nz = nz; cfg%nsteps = nsteps; cfg%dt = dt
    cfg%option = option; cfg%aerosol_option = aerosol_option
    cfg%l_tendency = l_tendency; cfg%l_warm = l_warm
    cfg%l_radar = l_radar; cfg%l_hail = l_hail

    if (cfg%nz < 2) call fail('&run: nz must be given and >= 2 (got '//istr(cfg%nz)//')')
    if (cfg%nz > nzmax) call fail('&run: nz exceeds the driver limit of '//istr(nzmax))
    if (cfg%nsteps < 0) call fail('&run: nsteps must be given and >= 0')
    if (.not. ieee_is_finite(cfg%dt) .or. cfg%dt <= 0.0_wp) &
         call fail('&run: dt must be given and > 0 (got '//rstr(cfg%dt)//')')

    ! Out-of-scope settings (plan assumption A1)
    if (cfg%aerosol_option /= 0) call fail('aerosol_option='//istr(cfg%aerosol_option)// &
         ' is out of scope (plan A1: aerosol processing); only aerosol_option=0 is supported')
    if (cfg%l_warm) call fail('l_warm=.true. is out of scope (plan A1); only l_warm=.false. is supported')
    ! The five digits of option are the number of moments of the cloud, rain,
    ! ice, snow and graupel distributions. Accepted: 22222 (double-moment) and
    ! 11111 (single-moment; set_mphys_switches turns this into l_kfsm, Kalli's
    ! single-moment scheme). A 0 digit leaves a species without a
    ! distribution, and mixed or 3-moment options are not supported.
    select case (cfg%option)
    case (22222)
    case (11111)
      call warn('option=11111 selects l_kfsm (single-moment scheme with fixed shape and '// &
           'N0 relations); it is not baselined (plan A1/T3)')
    case default
      call fail('option='//istr(cfg%option)// &
           ' is not supported; only option=22222 (double-moment) and 11111 (single-moment) are')
    end select
  end subroutine read_run_config

  ! Assign the allowed mphys_switches module variables from &overrides. Must
  ! be called AFTER set_mphys_switches: variables not named in the input keep
  ! the value left by set_mphys_switches. The variables listed here are
  ! consumed only after initialisation (verified in src/):
  !   max_step_length, max_sed_length : micro_main.F90 (substep counts)
  !   l_sed                           : micro_main.F90 (sedimentation block)
  !   activate_in_cloud               : activation.F90
  ! set_mphys_switches reads/changes max_step_length and max_sed_length only
  ! for casim_parent == parent_um (mphys_switches.F90:566-571).
  subroutine apply_overrides(file, cfg)
    character(len=*), intent(in) :: file
    type(run_config_t), intent(inout) :: cfg
    integer :: unit, ios, old_aic
    real(wp) :: old_step, old_sed
    logical :: old_lsed
    character(len=256) :: msg

    old_step = max_step_length; old_sed = max_sed_length
    old_lsed = l_sed; old_aic = activate_in_cloud

    call open_input(file, unit)
    rewind(unit)
    read(unit, nml=overrides, iostat=ios, iomsg=msg)
    if (ios > 0) call fail("cannot read &overrides group of '"//trim(file)//"': "//trim(msg))
    close(unit)

    if (.not. ieee_is_finite(max_step_length) .or. max_step_length <= 0.0_wp) &
         call fail('&overrides: max_step_length must be > 0')
    if (.not. ieee_is_finite(max_sed_length) .or. max_sed_length <= 0.0_wp) &
         call fail('&overrides: max_sed_length must be > 0')
    if (activate_in_cloud < 0 .or. activate_in_cloud > 2) &
         call fail('&overrides: activate_in_cloud must be 0, 1 or 2')

    cfg%override_text(1) = 'max_step_length    = '//rstr(max_step_length)//' (before overrides: '//rstr(old_step)//')'
    cfg%override_text(2) = 'max_sed_length     = '//rstr(max_sed_length)//' (before overrides: '//rstr(old_sed)//')'
    cfg%override_text(3) = 'l_sed              = '//merge('.true. ', '.false.', l_sed)// &
         ' (before overrides: '//merge('.true. ', '.false.', old_lsed)//')'
    cfg%override_text(4) = 'activate_in_cloud  = '//istr(activate_in_cloud)// &
         ' (before overrides: '//istr(old_aic)//')'
  end subroutine apply_overrides

  ! Copy a namelist array into out(1:nz), enforcing that exactly nz values
  ! were given (absent entirely: default, or an error if required).
  subroutine take_vec(name, arr, nzl, default, required, out, given)
    character(len=*), intent(in) :: name
    real(wp), intent(in) :: arr(nzmax)
    integer, intent(in) :: nzl
    real(wp), intent(in) :: default
    logical, intent(in) :: required
    real(wp), intent(out) :: out(nzl)
    logical, intent(out) :: given
    integer :: n

    n = count(arr /= unset)
    given = n > 0
    if (.not. given) then
      if (required) call fail('&profile: '//name//' is required')
      out = default
      return
    end if
    if (n /= nzl .or. any(arr(1:nzl) == unset)) &
         call fail(name//' has '//istr(n)//' values but nz='//istr(nzl)// &
         ' (every array must have exactly nz values)')
    out = arr(1:nzl)
    if (any(.not. ieee_is_finite(out))) call fail(name//' contains non-finite values (NaN/Inf)')
  end subroutine take_vec

  subroutine read_profile(file, cfg, st)
    character(len=*), intent(in) :: file
    type(run_config_t), intent(inout) :: cfg
    type(column_state_t), intent(out) :: st
    integer :: unit, ios, k, nzl, m
    character(len=256) :: msg
    logical :: g_temp, g_theta, g_rho, g
    real(wp) :: tmp(cfg%nz), hq(cfg%nz, 13), tk

    nzl = cfg%nz
    call allocate_column_state(st, nzl)
    call open_input(file, unit)

    dz = unset; pressure = unset; temperature = unset; theta = unset
    qv = unset; w = unset; rho = unset
    cf_liq = unset; cf_ice = unset; cf_snow = unset; cf_rain = unset; cf_graup = unset
    rewind(unit)
    read(unit, nml=profile, iostat=ios, iomsg=msg)
    if (ios == iostat_end) call fail("input file '"//trim(file)//"' has no &profile group")
    if (ios /= 0) call fail("cannot read &profile group of '"//trim(file)//"': "//trim(msg)// &
         ' (unknown variable name, too many values, or bad syntax)')

    q1 = unset; q2 = unset; q3 = unset; q4 = unset; q5 = unset; q6 = unset; q7 = unset
    q8 = unset; q9 = unset; q10 = unset; q11 = unset; q12 = unset; q13 = unset
    rewind(unit)
    read(unit, nml=hydrometeors, iostat=ios, iomsg=msg)
    if (ios > 0) call fail("cannot read &hydrometeors group of '"//trim(file)//"': "//trim(msg)// &
         ' (unknown variable name, too many values, or bad syntax)')
    close(unit)

    call take_vec('dz', dz, nzl, 0.0_wp, .true., st%dz, g)
    call take_vec('pressure', pressure, nzl, 0.0_wp, .true., st%pressure, g)
    call take_vec('qv', qv, nzl, 0.0_wp, .true., st%qv, g)
    call take_vec('w', w, nzl, 0.0_wp, .true., st%w, g)
    call take_vec('temperature', temperature, nzl, 0.0_wp, .false., st%temperature, g_temp)
    call take_vec('theta', theta, nzl, 0.0_wp, .false., tmp, g_theta)
    call take_vec('rho', rho, nzl, 0.0_wp, .false., st%rho, g_rho)
    if (g_temp .eqv. g_theta) &
         call fail('&profile: give exactly one of temperature or theta')
    call take_vec('cf_liq', cf_liq, nzl, 1.0_wp, .false., st%cf_liq, g)
    call take_vec('cf_ice', cf_ice, nzl, 1.0_wp, .false., st%cf_ice, g)
    call take_vec('cf_snow', cf_snow, nzl, 1.0_wp, .false., st%cf_snow, g)
    call take_vec('cf_rain', cf_rain, nzl, 1.0_wp, .false., st%cf_rain, g)
    call take_vec('cf_graup', cf_graup, nzl, 1.0_wp, .false., st%cf_graup, g)
    call take_vec('q1', q1, nzl, 0.0_wp, .false., hq(:,1), g)
    call take_vec('q2', q2, nzl, 0.0_wp, .false., hq(:,2), g)
    call take_vec('q3', q3, nzl, 0.0_wp, .false., hq(:,3), g)
    call take_vec('q4', q4, nzl, 0.0_wp, .false., hq(:,4), g)
    call take_vec('q5', q5, nzl, 0.0_wp, .false., hq(:,5), g)
    call take_vec('q6', q6, nzl, 0.0_wp, .false., hq(:,6), g)
    call take_vec('q7', q7, nzl, 0.0_wp, .false., hq(:,7), g)
    call take_vec('q8', q8, nzl, 0.0_wp, .false., hq(:,8), g)
    call take_vec('q9', q9, nzl, 0.0_wp, .false., hq(:,9), g)
    call take_vec('q10', q10, nzl, 0.0_wp, .false., hq(:,10), g)
    call take_vec('q11', q11, nzl, 0.0_wp, .false., hq(:,11), g)
    call take_vec('q12', q12, nzl, 0.0_wp, .false., hq(:,12), g)
    call take_vec('q13', q13, nzl, 0.0_wp, .false., hq(:,13), g)

    ! Sign and range checks on the given values
    if (any(st%dz <= 0.0_wp)) call fail('dz must be > 0 at every level (first bad level: ' &
         //istr(minloc(st%dz, 1))//')')
    if (any(st%pressure <= 0.0_wp)) call fail('pressure must be > 0 Pa at every level')
    if (g_temp .and. any(st%temperature <= 0.0_wp)) call fail('temperature must be > 0 K at every level')
    if (g_theta .and. any(tmp <= 0.0_wp)) call fail('theta must be > 0 K at every level')
    if (g_rho .and. any(st%rho <= 0.0_wp)) call fail('rho must be > 0 at every level')
    if (any(st%qv < 0.0_wp)) call fail('qv must be >= 0 at every level')
    do m = 1, 13
      if (any(hq(:,m) < 0.0_wp)) call fail(trim(q_names(m))//' (q'//istr(m)// &
           ') must be >= 0 at every level')
    end do
    if (any(st%cf_liq < 0.0_wp .or. st%cf_liq > 1.0_wp .or. &
            st%cf_ice < 0.0_wp .or. st%cf_ice > 1.0_wp .or. &
            st%cf_snow < 0.0_wp .or. st%cf_snow > 1.0_wp .or. &
            st%cf_rain < 0.0_wp .or. st%cf_rain > 1.0_wp .or. &
            st%cf_graup < 0.0_wp .or. st%cf_graup > 1.0_wp)) &
         call fail('cloud fractions must lie in [0,1]')

    ! Derived thermodynamics, same expressions and constants (mphys_constants
    ! Rd, cp; p_ref = 101325 Pa) as the REF column model:
    !   exner = (p/p_ref)**(Rd/cp);  theta = T/exner;  rho = p/(Rd*T)
    do k = 1, nzl
      st%exner(k) = (st%pressure(k)/p_ref) ** (Rd/cp)
      if (g_temp) then
        tk = st%temperature(k)
        st%theta(k) = tk / st%exner(k)
      else
        st%theta(k) = tmp(k)
        tk = st%theta(k) * st%exner(k)
        st%temperature(k) = tk
      end if
      if (.not. g_rho) st%rho(k) = st%pressure(k) / (Rd*tk)
    end do
    cfg%rho_derived = .not. g_rho
    cfg%theta_given = g_theta
    if (any(.not. ieee_is_finite(st%exner)) .or. any(.not. ieee_is_finite(st%theta)) .or. &
        any(.not. ieee_is_finite(st%rho)) .or. any(st%rho <= 0.0_wp)) &
         call fail('derived exner/theta/rho are not finite and positive')

    st%ql = hq(:,1); st%qr = hq(:,2); st%nl = hq(:,3); st%nr = hq(:,4); st%m3r = hq(:,5)
    st%qi = hq(:,6); st%qs = hq(:,7); st%qg = hq(:,8); st%ni = hq(:,9); st%ns = hq(:,10)
    st%ng = hq(:,11); st%m3s = hq(:,12); st%m3g = hq(:,13)
  end subroutine read_profile

  ! Warnings that depend on the switches set by set_mphys_switches: hydrometeor
  ! input in slots CASIM does not read, and mass/number pairs that disagree.
  subroutine warn_hydrometeors(st)
    use mphys_switches, only: nq_l, nq_r, nq_i, nq_s, nq_g
    type(column_state_t), intent(in) :: st

    ! slots: q1 ql, q2 qr, q3 nl, q4 nr, q5 m3r, q6 qi, q7 qs, q8 qg, q9 ni,
    ! q10 ns, q11 ng, q12 m3s, q13 m3g (see column_state_mod::map_q)
    if (nq_r <= 2 .and. any(st%m3r /= 0.0_wp)) call unused('q5_m3r')
    if (nq_s <= 2 .and. any(st%m3s /= 0.0_wp)) call unused('q12_m3s')
    if (nq_g <= 2 .and. any(st%m3g /= 0.0_wp)) call unused('q13_m3g')
    if (nq_i < 1 .and. any(st%qi /= 0.0_wp)) call unused('q6_qi')
    if (nq_s < 1 .and. any(st%qs /= 0.0_wp)) call unused('q7_qs')
    if (nq_g < 1 .and. any(st%qg /= 0.0_wp)) call unused('q8_qg')
    if (nq_i < 2 .and. any(st%ni /= 0.0_wp)) call unused('q9_ni')
    if (nq_s < 2 .and. any(st%ns /= 0.0_wp)) call unused('q10_ns')
    if (nq_g < 2 .and. any(st%ng /= 0.0_wp)) call unused('q11_ng')
    if (nq_l < 2 .and. any(st%nl /= 0.0_wp)) call unused('q3_nl')
    if (nq_r < 2 .and. any(st%nr /= 0.0_wp)) call unused('q4_nr')

    if (nq_l > 1) call pair('cloud (q1_ql, q3_nl)', st%ql, st%nl)
    if (nq_r > 1) call pair('rain (q2_qr, q4_nr)', st%qr, st%nr)
    if (nq_i > 1) call pair('ice (q6_qi, q9_ni)', st%qi, st%ni)
    if (nq_s > 1) call pair('snow (q7_qs, q10_ns)', st%qs, st%ns)
    if (nq_g > 1) call pair('graupel (q8_qg, q11_ng)', st%qg, st%ng)

  contains
    subroutine unused(nm)
      character(len=*), intent(in) :: nm
      call warn(nm//' has non-zero input but is not used by this option; CASIM ignores it')
    end subroutine unused

    subroutine pair(nm, mass, num)
      character(len=*), intent(in) :: nm
      real(wp), intent(in) :: mass(:), num(:)
      logical :: bad(size(mass))
      bad = (mass > 0.0_wp .and. num == 0.0_wp) .or. (mass == 0.0_wp .and. num > 0.0_wp)
      if (any(bad)) call warn(nm//': mass>0 with number=0 (or the reverse) at '// &
           istr(count(bad))//' level(s), first at level '//istr(findloc(bad, .true., 1)))
    end subroutine pair
  end subroutine warn_hydrometeors

end module column_input_mod
