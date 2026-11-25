! Plain-text output for the offline CASIM column driver.
!
! Layout (same as the REF column model, but ES24.16 instead of ES16.7):
!   one file per variable in the output directory; one row per output time
!   (t=0 first, then each step); one column per level for profile variables,
!   a single value per row for scalars. time.txt and height.txt give the axes.
! At t=0 no microphysics has run, so process-rate/tendency/radar diagnostics
! and scalar diagnostics are written as zero (as in the REF column model);
! prognostics, w, rho, pressure and exner are the real initial values.
module column_output_mod
  use variable_precision, only: wp
  use column_state_mod, only: column_state_t, map_q, nq_micro, q_names
  use generic_diagnostic_variables, only: casdiags
  use column_input_mod, only: fail
  implicit none
  private

  public :: output_open, output_write_step, output_close

  integer, parameter :: nprog = 2 + nq_micro
  integer, parameter :: nprof = 4   ! w, rho, pressure, exner
  integer, parameter :: ndiag = 83   ! REF list of 87 minus w, rho, pressure, exner
  integer, parameter :: nscal_max = 12

  character(len=12), parameter :: diag_names(ndiag) = [character(len=12) :: &
       'rainfall_3d', 'snowfall_3d', 'snowonly_3d', 'graupfall_3d', 'dth_total', &
       'dqv_total', 'dqc', 'dqr', 'dqi', 'dqs', 'dqg', &
       'dbz_tot', 'dbz_g', 'dbz_i', 'dbz_s', 'dbz_l', 'dbz_r', &
       'phomc', 'pinuc', 'pidep', 'psdep', 'piacw', 'psacw', 'psacr', 'pisub', 'pssub', &
       'pimlt', 'psmlt', 'psaut', 'psaci', 'praut', 'pracw', 'prevp', 'pgacw', 'pgacs', &
       'pgmlt', 'pgsub', 'psedi', 'pseds', 'psedr', 'psedg', 'psedl', 'pcond', 'phomr', &
       'nhomc', 'nhomr', 'nihal', 'ninuc', 'nsedi', 'nseds', 'nsedg', 'nraut', 'nsedl', &
       'nracw', 'nracr', 'nsedr', 'nrevp', 'nisub', 'nssub', 'nsaut', 'nsaci', 'ngacs', &
       'ngsub', 'niacw', 'nsacw', 'nsacr', 'nimlt', 'nsmlt', 'ngacw', 'ngmlt', 'pihal', &
       'praci_g', 'praci_r', 'praci_i', 'nraci_g', 'nraci_r', 'nraci_i', 'pidps', 'nidps', &
       'pgaci', 'ngaci', 'niics_s', 'niics_i']
  character(len=12), parameter :: prof_names(nprof) = [character(len=12) :: &
       'w', 'rho', 'pressure', 'exner']
  character(len=16), parameter :: scal_names(nscal_max) = [character(len=16) :: &
       'surface_rain', 'surface_snow', 'surface_graup', 'lwp', 'rwp', 'iwp', 'swp', &
       'gwp', 'surface_cloud', 'hail_d_max_sfc', 'hail_flag_sfc', 'hail_precip_rate']

  integer :: nz = 0
  integer :: time_unit = -1
  integer :: prog_unit(nprog), prof_unit(nprof), diag_unit(ndiag), scal_unit(nscal_max)
  logical :: diag_on(ndiag), scal_on(nscal_max)
  character(len=32) :: rowfmt

contains

  subroutine open_one(dir, name, unit)
    character(len=*), intent(in) :: dir, name
    integer, intent(out) :: unit
    integer :: ios
    open(newunit=unit, file=dir//'/'//trim(name)//'.txt', status='replace', &
         action='write', iostat=ios)
    if (ios /= 0) call fail('cannot create output file '//dir//'/'//trim(name)//'.txt')
  end subroutine open_one

  subroutine output_open(outdir, st, l_radar, l_hail)
    character(len=*), intent(in) :: outdir
    type(column_state_t), intent(in) :: st
    logical, intent(in) :: l_radar, l_hail
    integer :: k, m, hunit
    real(wp) :: zc

    nz = st%nz
    write(rowfmt, '(A,I0,A)') '(', nz, 'ES24.16)'
    call execute_command_line("mkdir -p '"//outdir//"'", exitstat=m)
    if (m /= 0) call fail('cannot create output directory '//outdir)

    ! Cell-centre heights from the layer thicknesses
    call open_one(outdir, 'height', hunit)
    zc = 0.0_wp
    do k = 1, nz
      write(hunit, '(ES24.16)') zc + 0.5_wp*st%dz(k)
      zc = zc + st%dz(k)
    end do
    close(hunit)

    call open_one(outdir, 'time', time_unit)
    ! prognostics: qv, theta, q1..q13
    call open_one(outdir, 'qv', prog_unit(1))
    call open_one(outdir, 'theta', prog_unit(2))
    do m = 1, nq_micro
      call open_one(outdir, q_names(m), prog_unit(2+m))
    end do
    do m = 1, nprof
      call open_one(outdir, prof_names(m), prof_unit(m))
    end do
    do m = 1, ndiag
      diag_on(m) = .true.
      if (diag_names(m)(1:4) == 'dbz_') diag_on(m) = l_radar
      if (diag_on(m)) call open_one(outdir, diag_names(m), diag_unit(m))
    end do
    scal_on = .true.
    scal_on(10:12) = l_hail
    do m = 1, nscal_max
      if (scal_on(m)) call open_one(outdir, scal_names(m), scal_unit(m))
    end do
  end subroutine output_open

  ! Write one output time. step_done=.false. for t=0 (zero diagnostics).
  subroutine output_write_step(t, st, step_done)
    real(wp), intent(in) :: t
    type(column_state_t), intent(inout) :: st
    logical, intent(in) :: step_done
    real(wp) :: qvp(nz,1,1), thp(nz,1,1), qp(nz,1,1,nq_micro), zero(nz)
    integer :: m

    write(time_unit, '(ES24.16)') t
    call map_q(st, qvp, thp, qp, .true.)
    write(prog_unit(1), rowfmt) qvp(:,1,1)
    write(prog_unit(2), rowfmt) thp(:,1,1)
    do m = 1, nq_micro
      write(prog_unit(2+m), rowfmt) qp(:,1,1,m)
    end do
    write(prof_unit(1), rowfmt) st%w
    write(prof_unit(2), rowfmt) st%rho
    write(prof_unit(3), rowfmt) st%pressure
    write(prof_unit(4), rowfmt) st%exner

    zero = 0.0_wp
    do m = 1, ndiag
      if (.not. diag_on(m)) cycle
      if (step_done) then
        write(diag_unit(m), rowfmt) get_diag(trim(diag_names(m)))
      else
        write(diag_unit(m), rowfmt) zero
      end if
    end do
    do m = 1, nscal_max
      if (.not. scal_on(m)) cycle
      if (step_done) then
        write(scal_unit(m), '(ES24.16)') get_scalar(trim(scal_names(m)))
      else
        write(scal_unit(m), '(ES24.16)') 0.0_wp
      end if
    end do
  end subroutine output_write_step

  subroutine output_close()
    integer :: m
    close(time_unit)
    do m = 1, nprog; close(prog_unit(m)); end do
    do m = 1, nprof; close(prof_unit(m)); end do
    do m = 1, ndiag; if (diag_on(m)) close(diag_unit(m)); end do
    do m = 1, nscal_max; if (scal_on(m)) close(scal_unit(m)); end do
  end subroutine output_close

  function get_scalar(name) result(v)
    character(len=*), intent(in) :: name
    real(wp) :: v
    select case (name)
    case ('surface_rain');  v = real(casdiags % SurfaceRainR(1,1), wp)
    case ('surface_snow');  v = real(casdiags % SurfaceSnowR(1,1), wp)
    case ('surface_graup'); v = real(casdiags % SurfaceGraupR(1,1), wp)
    case ('lwp');           v = real(casdiags % lwp(1,1), wp)
    case ('rwp');           v = real(casdiags % rwp(1,1), wp)
    case ('iwp');           v = real(casdiags % iwp(1,1), wp)
    case ('swp');           v = real(casdiags % swp(1,1), wp)
    case ('gwp');           v = real(casdiags % gwp(1,1), wp)
    case ('surface_cloud'); v = real(casdiags % SurfaceCloudR(1,1), wp)
    case ('hail_d_max_sfc');   v = real(casdiags % hail_d_max_sfc(1,1), wp)
    case ('hail_flag_sfc');    v = real(casdiags % hail_flag_sfc(1,1), wp)
    case ('hail_precip_rate'); v = real(casdiags % hail_precip_rate(1,1), wp)
    case default
      call fail('internal error: unknown scalar diagnostic '//name)
    end select
  end function get_scalar

  ! casdiags fields are default REAL; widened to working precision on output.
  function get_diag(name) result(v)
    character(len=*), intent(in) :: name
    real(wp) :: v(nz)
    select case (name)
    case ('rainfall_3d');  v = real(casdiags % rainfall_3d(1,1,:), wp)
    case ('snowfall_3d');  v = real(casdiags % snowfall_3d(1,1,:), wp)
    case ('snowonly_3d');  v = real(casdiags % snowonly_3d(1,1,:), wp)
    case ('graupfall_3d'); v = real(casdiags % graupfall_3d(1,1,:), wp)
    case ('dth_total');    v = real(casdiags % dth_total(1,1,:), wp)
    case ('dqv_total');    v = real(casdiags % dqv_total(1,1,:), wp)
    case ('dqc');          v = real(casdiags % dqc(1,1,:), wp)
    case ('dqr');          v = real(casdiags % dqr(1,1,:), wp)
    case ('dqi');          v = real(casdiags % dqi(1,1,:), wp)
    case ('dqs');          v = real(casdiags % dqs(1,1,:), wp)
    case ('dqg');          v = real(casdiags % dqg(1,1,:), wp)
    case ('dbz_tot');      v = real(casdiags % dbz_tot(1,1,:), wp)
    case ('dbz_g');        v = real(casdiags % dbz_g(1,1,:), wp)
    case ('dbz_i');        v = real(casdiags % dbz_i(1,1,:), wp)
    case ('dbz_s');        v = real(casdiags % dbz_s(1,1,:), wp)
    case ('dbz_l');        v = real(casdiags % dbz_l(1,1,:), wp)
    case ('dbz_r');        v = real(casdiags % dbz_r(1,1,:), wp)
    case ('phomc');        v = real(casdiags % phomc(1,1,:), wp)
    case ('pinuc');        v = real(casdiags % pinuc(1,1,:), wp)
    case ('pidep');        v = real(casdiags % pidep(1,1,:), wp)
    case ('psdep');        v = real(casdiags % psdep(1,1,:), wp)
    case ('piacw');        v = real(casdiags % piacw(1,1,:), wp)
    case ('psacw');        v = real(casdiags % psacw(1,1,:), wp)
    case ('psacr');        v = real(casdiags % psacr(1,1,:), wp)
    case ('pisub');        v = real(casdiags % pisub(1,1,:), wp)
    case ('pssub');        v = real(casdiags % pssub(1,1,:), wp)
    case ('pimlt');        v = real(casdiags % pimlt(1,1,:), wp)
    case ('psmlt');        v = real(casdiags % psmlt(1,1,:), wp)
    case ('psaut');        v = real(casdiags % psaut(1,1,:), wp)
    case ('psaci');        v = real(casdiags % psaci(1,1,:), wp)
    case ('praut');        v = real(casdiags % praut(1,1,:), wp)
    case ('pracw');        v = real(casdiags % pracw(1,1,:), wp)
    case ('prevp');        v = real(casdiags % prevp(1,1,:), wp)
    case ('pgacw');        v = real(casdiags % pgacw(1,1,:), wp)
    case ('pgacs');        v = real(casdiags % pgacs(1,1,:), wp)
    case ('pgmlt');        v = real(casdiags % pgmlt(1,1,:), wp)
    case ('pgsub');        v = real(casdiags % pgsub(1,1,:), wp)
    case ('psedi');        v = real(casdiags % psedi(1,1,:), wp)
    case ('pseds');        v = real(casdiags % pseds(1,1,:), wp)
    case ('psedr');        v = real(casdiags % psedr(1,1,:), wp)
    case ('psedg');        v = real(casdiags % psedg(1,1,:), wp)
    case ('psedl');        v = real(casdiags % psedl(1,1,:), wp)
    case ('pcond');        v = real(casdiags % pcond(1,1,:), wp)
    case ('phomr');        v = real(casdiags % phomr(1,1,:), wp)
    case ('nhomc');        v = real(casdiags % nhomc(1,1,:), wp)
    case ('nhomr');        v = real(casdiags % nhomr(1,1,:), wp)
    case ('nihal');        v = real(casdiags % nihal(1,1,:), wp)
    case ('ninuc');        v = real(casdiags % ninuc(1,1,:), wp)
    case ('nsedi');        v = real(casdiags % nsedi(1,1,:), wp)
    case ('nseds');        v = real(casdiags % nseds(1,1,:), wp)
    case ('nsedg');        v = real(casdiags % nsedg(1,1,:), wp)
    case ('nraut');        v = real(casdiags % nraut(1,1,:), wp)
    case ('nsedl');        v = real(casdiags % nsedl(1,1,:), wp)
    case ('nracw');        v = real(casdiags % nracw(1,1,:), wp)
    case ('nracr');        v = real(casdiags % nracr(1,1,:), wp)
    case ('nsedr');        v = real(casdiags % nsedr(1,1,:), wp)
    case ('nrevp');        v = real(casdiags % nrevp(1,1,:), wp)
    case ('nisub');        v = real(casdiags % nisub(1,1,:), wp)
    case ('nssub');        v = real(casdiags % nssub(1,1,:), wp)
    case ('nsaut');        v = real(casdiags % nsaut(1,1,:), wp)
    case ('nsaci');        v = real(casdiags % nsaci(1,1,:), wp)
    case ('ngacs');        v = real(casdiags % ngacs(1,1,:), wp)
    case ('ngsub');        v = real(casdiags % ngsub(1,1,:), wp)
    case ('niacw');        v = real(casdiags % niacw(1,1,:), wp)
    case ('nsacw');        v = real(casdiags % nsacw(1,1,:), wp)
    case ('nsacr');        v = real(casdiags % nsacr(1,1,:), wp)
    case ('nimlt');        v = real(casdiags % nimlt(1,1,:), wp)
    case ('nsmlt');        v = real(casdiags % nsmlt(1,1,:), wp)
    case ('ngacw');        v = real(casdiags % ngacw(1,1,:), wp)
    case ('ngmlt');        v = real(casdiags % ngmlt(1,1,:), wp)
    case ('pihal');        v = real(casdiags % pihal(1,1,:), wp)
    case ('praci_g');      v = real(casdiags % praci_g(1,1,:), wp)
    case ('praci_r');      v = real(casdiags % praci_r(1,1,:), wp)
    case ('praci_i');      v = real(casdiags % praci_i(1,1,:), wp)
    case ('nraci_g');      v = real(casdiags % nraci_g(1,1,:), wp)
    case ('nraci_r');      v = real(casdiags % nraci_r(1,1,:), wp)
    case ('nraci_i');      v = real(casdiags % nraci_i(1,1,:), wp)
    case ('pidps');        v = real(casdiags % pidps(1,1,:), wp)
    case ('nidps');        v = real(casdiags % nidps(1,1,:), wp)
    case ('pgaci');        v = real(casdiags % pgaci(1,1,:), wp)
    case ('ngaci');        v = real(casdiags % ngaci(1,1,:), wp)
    case ('niics_s');      v = real(casdiags % niics_s(1,1,:), wp)
    case ('niics_i');      v = real(casdiags % niics_i(1,1,:), wp)
    case default
      v = 0.0_wp
      call fail('internal error: unknown diagnostic '//name)
    end select
  end function get_diag

end module column_output_mod
