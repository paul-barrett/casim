! Typed single-column state for the offline CASIM driver, and the ONE routine
! that maps it to/from the q1..q13 / qv / theta argument layout of
! shipway_microphysics.
module column_state_mod
  use variable_precision, only: wp
  implicit none
  private

  public :: column_state_t, allocate_column_state, map_q
  public :: nq_micro, q_names

  integer, parameter :: nq_micro = 13

  ! Names of q1..q13 (also used for the output file names).
  character(len=8), parameter :: q_names(nq_micro) = [character(len=8) :: &
       'q1_ql', 'q2_qr', 'q3_nl', 'q4_nr', 'q5_m3r', 'q6_qi', 'q7_qs',   &
       'q8_qg', 'q9_ni', 'q10_ns', 'q11_ng', 'q12_m3s', 'q13_m3g']

  type column_state_t
    integer :: nz = 0
    ! Fixed profile (not changed by microphysics)
    real(wp), allocatable :: dz(:), pressure(:), exner(:), rho(:), w(:)
    real(wp), allocatable :: temperature(:)
    real(wp), allocatable :: cf_liq(:), cf_ice(:), cf_snow(:), cf_rain(:), cf_graup(:)
    ! Prognostics. Number mixing ratios are per kg of air.
    real(wp), allocatable :: qv(:), theta(:)
    real(wp), allocatable :: ql(:), qr(:), nl(:), nr(:), m3r(:)
    real(wp), allocatable :: qi(:), qs(:), qg(:), ni(:), ns(:), ng(:)
    real(wp), allocatable :: m3s(:), m3g(:)
  end type column_state_t

contains

  subroutine allocate_column_state(st, nz)
    type(column_state_t), intent(out) :: st
    integer, intent(in) :: nz

    st%nz = nz
    allocate(st%dz(nz), st%pressure(nz), st%exner(nz), st%rho(nz), st%w(nz))
    allocate(st%temperature(nz))
    allocate(st%cf_liq(nz), st%cf_ice(nz), st%cf_snow(nz), st%cf_rain(nz), st%cf_graup(nz))
    allocate(st%qv(nz), st%theta(nz))
    allocate(st%ql(nz), st%qr(nz), st%nl(nz), st%nr(nz), st%m3r(nz))
    allocate(st%qi(nz), st%qs(nz), st%qg(nz), st%ni(nz), st%ns(nz), st%ng(nz))
    allocate(st%m3s(nz), st%m3g(nz))
    st%dz = 0.0_wp; st%pressure = 0.0_wp; st%exner = 0.0_wp; st%rho = 0.0_wp
    st%w = 0.0_wp; st%temperature = 0.0_wp
    st%cf_liq = 1.0_wp; st%cf_ice = 1.0_wp; st%cf_snow = 1.0_wp
    st%cf_rain = 1.0_wp; st%cf_graup = 1.0_wp
    st%qv = 0.0_wp; st%theta = 0.0_wp
    st%ql = 0.0_wp; st%qr = 0.0_wp; st%nl = 0.0_wp; st%nr = 0.0_wp; st%m3r = 0.0_wp
    st%qi = 0.0_wp; st%qs = 0.0_wp; st%qg = 0.0_wp; st%ni = 0.0_wp; st%ns = 0.0_wp
    st%ng = 0.0_wp; st%m3s = 0.0_wp; st%m3g = 0.0_wp
  end subroutine allocate_column_state

  ! The only place where the typed prognostics are related to q1..q13.
  !
  ! Mapping, as consumed by shipway_microphysics (src/micro_main.F90, input
  ! copy at lines 586-600; the dq* tendencies/increments use the same slots,
  ! lines 601-615; the returned values are written at lines 701-717):
  !
  !   argument  q index      typed field   (micro_main.F90 line of the input copy)
  !   qv        -            qv            586
  !   theta     -            theta         587
  !   q1        i_ql         ql            588
  !   q2        i_qr         qr            589
  !   q3        i_nl         nl            590
  !   q4        i_nr         nr            591
  !   q5        i_m3r        m3r           592
  !   q6        i_qi         qi            593
  !   q7        i_qs         qs            594
  !   q8        i_qg         qg            595
  !   q9        i_ni         ni            596
  !   q10       i_ns         ns            597
  !   q11       i_ng         ng            598
  !   q12       i_m3s        m3s           599
  !   q13       i_m3g        m3g           600
  !
  ! to_q = .true. : copy state -> (qv, theta, q); .false. : copy (qv, theta, q)
  ! -> state. Arrays have shape (nz,1,1[,13]) as expected by CASIM.
  subroutine map_q(st, qv, theta, q, to_q)
    type(column_state_t), intent(inout) :: st
    real(wp), intent(inout) :: qv(:,:,:), theta(:,:,:), q(:,:,:,:)
    logical, intent(in) :: to_q

    if (to_q) then
      qv(:,1,1) = st%qv;  theta(:,1,1) = st%theta
      q(:,1,1,1)  = st%ql;  q(:,1,1,2)  = st%qr
      q(:,1,1,3)  = st%nl;  q(:,1,1,4)  = st%nr;  q(:,1,1,5)  = st%m3r
      q(:,1,1,6)  = st%qi;  q(:,1,1,7)  = st%qs;  q(:,1,1,8)  = st%qg
      q(:,1,1,9)  = st%ni;  q(:,1,1,10) = st%ns;  q(:,1,1,11) = st%ng
      q(:,1,1,12) = st%m3s; q(:,1,1,13) = st%m3g
    else
      st%qv = qv(:,1,1);  st%theta = theta(:,1,1)
      st%ql  = q(:,1,1,1);  st%qr  = q(:,1,1,2)
      st%nl  = q(:,1,1,3);  st%nr  = q(:,1,1,4);  st%m3r = q(:,1,1,5)
      st%qi  = q(:,1,1,6);  st%qs  = q(:,1,1,7);  st%qg  = q(:,1,1,8)
      st%ni  = q(:,1,1,9);  st%ns  = q(:,1,1,10); st%ng  = q(:,1,1,11)
      st%m3s = q(:,1,1,12); st%m3g = q(:,1,1,13)
    end if
  end subroutine map_q

end module column_state_mod
