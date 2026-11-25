! Minimal stand-in for the UM "umPrintMgr" module.
! src/hail_diag_fast_mod.F90 imports umPrint and umMessage but never uses
! them, so this stub only needs to make the import resolve. umPrint is a
! no-op and umMessage is a plain character buffer, as in the UM.
module umPrintMgr
  implicit none
  character(len=300) :: umMessage = ''

contains

  subroutine umPrint(str, level, src, pe, model, stream, line, ldbg, warning)
    character(len=*), intent(in) :: str
    integer, intent(in), optional :: level
    character(len=*), intent(in), optional :: src
    integer, intent(in), optional :: pe
    character(len=*), intent(in), optional :: model
    integer, intent(in), optional :: stream
    integer, intent(in), optional :: line
    logical, intent(in), optional :: ldbg
    logical, intent(in), optional :: warning
    ! No-op: nothing is printed
  end subroutine umPrint

end module umPrintMgr
