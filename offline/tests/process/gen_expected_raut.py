#!/usr/bin/env python3
"""Independent expected values for test_raut.F90 (T4.5a).

Usage: gen_expected_raut.py C_X [--lib-dnumber2 VALUE] [--cube perop|once|double]

C_X is rain_params%c_x as printed by test_raut (ES24.16).  --lib-dnumber2 is
the library's level-1 rain-number tendency (printed by test_raut); the script
reports how each evaluation of (50.0E-6)**3 compares with it.  --cube chooses
the one used for the float32-replica values (default: perop).

Formulas: KK2000 autoconversion as in src/autoconversion.F90:66-155 with
dt = 10, rho = 1 and four levels.  Python stdlib only.

Two sets of values are produced:
  f32   - every default-real literal of the Fortran source rounded to float32
          and promoted (what gfortran does): the replica of the source;
  exact - the decimal literals as written.
"""
import math
import struct
import sys


def f32(v):
    return struct.unpack('f', struct.pack('f', v))[0]


DT, RHO = 10.0, 1.0
# (label, cf, ql, nl)
LEVELS = [
    ('1 uncapped', 1.0, 1.0e-3, 1.0e8),
    ('2 both caps', 1.0, 1.0e-3, 1.0e5),
    ('3 below ql_small', 1.0, 1.0e-10, 1.0e8),
    ('4 cf=0.5 (level 1 in-cloud)', 0.5, 5.0e-4, 5.0e7),
]
# Default-real literals in raut's KK2000 path (autoconversion.F90:68-109) and
# the thresholds (thresholds.F90), which are also default-real literals.
LITERALS = {'1350.': 1350.0, '.25': 0.25, '2.47': 2.47, '1.79': 1.79,
            '1.e6': 1.0e6, '1000.0E6': 1000.0e6, '2.0': 2.0, '3.0': 3.0,
            '50.0E-6': 50.0e-6, 'cfliq_small': 1.0e-3,
            'ql_small': 1.0e-9, 'nl_small': 1.0e-6}


def cube(a, how):
    """(50.0E-6)**3, a being the value of the literal."""
    if how == 'perop':      # float32 arithmetic, rounded after each product
        return f32(f32(a * a) * a)
    if how == 'once':       # exact cube of the float32 value, rounded once
        return f32(a ** 3)
    return a ** 3           # cube evaluated in double


def rates(cf, ql, nl, c_x, lit, how):
    """(dmass, dnumber1, dnumber2, branches) grid-mean, or None if untouched."""
    cfl = cf if cf > lit['cfliq_small'] else lit['cfliq_small']
    qc, nc = ql / cfl, nl / cfl
    if not (qc * cfl > lit['ql_small'] and nc * cfl > lit['nl_small']):
        return None
    dmass = lit['1350.'] * qc ** lit['2.47'] * (nc / lit['1.e6'] * RHO) ** (-lit['1.79'])
    capped = lit['.25'] * qc / DT
    branches = []
    if capped < dmass:
        branches.append('dmass cap')
    dmass = min(capped, dmass)
    d1 = dmass / (qc / nc)
    mu = min(15.0, lit['1000.0E6'] / nc + lit['2.0'])
    d2 = dmass / (c_x * (mu / lit['3.0']) * cube(lit['50.0E-6'], how))
    if d2 > d1:
        branches.append('dnumber2 limit')
    d2 = min(d2, d1)
    return (dmass * cfl, d1 * cfl, d2 * cfl, branches or ['none'])


def main(argv):
    cube_how, lib, args = 'perop', None, []
    it = iter(argv)
    for a in it:
        if a == '--cube':
            cube_how = next(it)
        elif a == '--lib-dnumber2':
            lib = float(next(it))
        else:
            args.append(a)
    if len(args) != 1 or cube_how not in ('perop', 'once', 'double'):
        sys.exit(__doc__)
    c_x = float(args[0])

    lit32 = {k: f32(v) for k, v in LITERALS.items()}
    print('c_x used (library)   :', repr(c_x))
    for name, ref in (('pi/6*997 exact', math.pi / 6 * 997.0),
                      ('float32(pi)*997/6', f32(math.pi) * 997.0 / 6.0),
                      ('pi/6*1000 exact', math.pi / 6 * 1000.0)):
        print('c_x %-17s: %r  library rel diff %.3e' % (name, ref, (c_x - ref) / ref))
    print('literals changed by float32 rounding:')
    for k, v in LITERALS.items():
        if lit32[k] != v:
            print('  %-12s %r -> %r (rel %.2e)' % (k, v, lit32[k], (lit32[k] - v) / v))
    print('  unchanged:', ', '.join(k for k in LITERALS if lit32[k] == LITERALS[k]))

    print('(50.0E-6)**3 evaluations (level-1 dnumber2 for each):')
    ref = None
    for how in ('perop', 'once', 'double'):
        d2 = rates(1.0, 1.0e-3, 1.0e8, c_x, lit32, how)[2]
        ref = ref or d2
        msg = '  %-6s cube=%r dnumber2=%r (rel to perop %.2e)' % (
            how, cube(lit32['50.0E-6'], how), d2, (d2 - ref) / ref)
        if lib is not None:
            msg += ' | rel to library %.2e' % ((d2 - lib) / lib)
        print(msg)

    res32 = [rates(cf, ql, nl, c_x, lit32, cube_how) for _, cf, ql, nl in LEVELS]
    resex = [rates(cf, ql, nl, c_x, LITERALS, 'double') for _, cf, ql, nl in LEVELS]

    for res in (res32, resex):
        assert res[0][3] == ['none']
        assert res[1][3] == ['dmass cap', 'dnumber2 limit'], res[1][3]
        assert res[1][1] == res[1][2]  # dnumber2 limited to dnumber1
        assert res[2] is None          # below ql_small
        assert res[3][3] == ['none']
        # independent (identity): level 4 is level 1 times cf = 0.5
        assert all(math.isclose(a, 0.5 * b, rel_tol=1e-15) for a, b in zip(res[3][:3], res[0][:3]))

    print()
    print('%-5s %-28s %-17s %-17s %-17s %-17s' % ('set', 'level', 'dmass', 'dnumber1', 'dnumber2', 'branches'))
    for tag, res in (('f32', res32), ('exact', resex)):
        for (lab, _, _, _), r in zip(LEVELS, res):
            vals = ('0', '0', '0') if r is None else tuple('%.10e' % x for x in r[:3])
            print('%-5s %-28s %-17s %-17s %-17s %s' % (
                tag, lab, *vals, 'below threshold' if r is None else ', '.join(r[3])))
    print('max relative difference f32 vs exact:')
    for j, q in enumerate(('dmass', 'dnumber1', 'dnumber2')):
        print('  %-9s %.3e' % (q, max(abs(a[j] - b[j]) / b[j] for a, b in zip(res32, resex) if a)))

    print()
    print('! Fortran parameter lines (paste into test_raut.F90)')
    print('real(wp), parameter :: cx_gen = %r_wp' % c_x)
    for name, res in (('f32', res32), ('ex', resex)):
        for j, q in enumerate(('dmass', 'dnumber1', 'dnumber2')):
            vals = ', '.join('%r_wp' % (0.0 if r is None else r[j]) for r in res)
            print('real(wp), parameter :: %s_%s(4) = [ %s ]' % (name, q, vals))


if __name__ == '__main__':
    main(sys.argv[1:])
