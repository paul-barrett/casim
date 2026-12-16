#!/usr/bin/env python3
"""Expected values for test_erfc.F90.  Python 3 standard library only.

Usage: gen_expected_erfc.py            print Fortran parameter lines (stdout)
       gen_expected_erfc.py --compare  print the series value, math.erfc and
                                       their relative difference per point

math.erfc is not used as the expected value: on this platform (CPython 3.9,
HAVE_ERFC) it is the system libm erfc, the same routine as the gfortran
intrinsic behind casim_erfc, so it would not be independent (checked: ctypes
bit for bit on 300017 points; the test binary calls libm erfc).  The expected
value is instead evaluated with `decimal` at high working precision:

    erf(x) = 2/sqrt(pi) * exp(-x^2) * sum_{n>=0} 2^n x^(2n+1) / (2n+1)!!
    erfc(x) = 1 - erf(x)

The series has only positive terms for x > 0 (no cancellation); the working
precision is raised with x^2 so that 1 - erf(x) keeps 60 significant digits
even where erfc is tiny.  It is odd in x, so negative x needs no special case.
The result is rounded once to a double by float(Decimal).
"""
import math
import sys
from decimal import Decimal, localcontext

POINTS = [0.0, 1e-12, 5e-11, 1e-10, 1e-8, 0.01, 0.1, 0.5, 1.0, 2.0, 3.0,
          5.0, 10.0, -1.0, -3.0, 20.0, 26.0]


def decimal_pi():
    # Recipe from the decimal module documentation.
    from decimal import getcontext
    getcontext().prec += 2
    three = Decimal(3)
    lasts, t, s, n, na, d, da = 0, three, 3, 1, 0, 0, 24
    while s != lasts:
        lasts = s
        n, na = n + na, na + 8
        d, da = d + da, da + 32
        t = (t * n) / d
        s += t
    getcontext().prec -= 2
    return +s


def erfc_series(x):
    with localcontext() as ctx:
        ctx.prec = 65 + int(0.4343 * x * x)
        xd = Decimal(x)
        x2 = xd * xd
        term = total = xd
        n = 0
        while abs(term) > abs(total) * Decimal(10) ** -ctx.prec:
            term = term * 2 * x2 / (2 * n + 3)
            total += term
            n += 1
        erf = 2 / decimal_pi().sqrt() * (-x2).exp() * total
        return 1 - erf


def tag(x):
    return repr(x).replace('-', 'm').replace('.', 'p').replace('+', '')


def main():
    compare = sys.argv[1:] == ['--compare']
    if sys.argv[1:] and not compare:
        sys.exit(__doc__)
    for x in POINTS:
        expected = float(erfc_series(x))
        if compare:
            ref = math.erfc(x)
            print('%-8r %.17e %.17e %.2e' % (x, expected, ref, abs(ref - expected) / expected))
        else:
            print('real(wp), parameter :: x_%s = %r_wp' % (tag(x), x))
            print('real(wp), parameter :: erfc_%s = %r_wp' % (tag(x), expected))


if __name__ == '__main__':
    main()
