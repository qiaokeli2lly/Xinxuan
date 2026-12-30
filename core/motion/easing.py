"""缓动函数集合（线性、二次、三次、平滑阶跃等）。"""

import math


class Easing:
    @staticmethod
    def linear(t):
        return t

    @staticmethod
    def ease_in_quad(t):
        return t * t

    @staticmethod
    def ease_out_quad(t):
        return 1.0 - (1.0 - t) ** 2

    @staticmethod
    def ease_in_out_cubic(t):
        if t < 0.5:
            return 4.0 * t ** 3
        return 1.0 - (-2.0 * t + 2.0) ** 3 / 2.0

    @staticmethod
    def smoothstep(t):
        return t * t * (3.0 - 2.0 * t)

    @staticmethod
    def cubic_bezier(x1, y1, x2, y2):
        def _bx(a, b, t):
            mt = 1.0 - t
            return 3 * mt * mt * t * a + 3 * mt * t * t * b + t ** 3

        def _dbx(a, b, t):
            mt = 1.0 - t
            return 3 * mt * mt * a + 6 * mt * t * (b - a) + 3 * t * t * (1.0 - b)

        def fn(tx):
            if tx <= 0.0:
                return 0.0
            if tx >= 1.0:
                return 1.0
            t = tx
            for _ in range(8):
                err = _bx(x1, x2, t) - tx
                if abs(err) < 1e-7:
                    break
                d = _dbx(x1, x2, t)
                if abs(d) < 1e-7:
                    break
                t = max(0.0, min(1.0, t - err / d))
            return _bx(y1, y2, t)

        return fn
