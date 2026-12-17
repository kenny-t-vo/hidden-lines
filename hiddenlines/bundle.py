"""Snap and source queries for shallow bundles spanning the same two x coordinates."""
import numpy as np
from numba import njit


@njit(cache=True)
def _hot(y0, y1, left, right, bottom, height):
    # perimeter order from bottom left. chords cross iff their ends interleave.
    x0, x1 = int(round(left)), int(round(right))
    hot = np.zeros((x1 - x0 + 1, height), np.bool_)
    for y in y0:
        hot[0, int(round(y)) - bottom] = True
    for y in y1:
        hot[-1, int(round(y)) - bottom] = True
    slope = (y1 - y0) / (right - left)
    ends = np.empty(4 * len(y0))
    stack = np.empty(2 * len(y0), np.int64)
    for col in range(x1 - x0 + 1):
        x = col + x0
        low, high = max(left, x - 0.5), min(right, x + 0.5)
        count = 0
        for j in range(len(y0)):
            a = y0[j] + (low - left) * slope[j]
            b = y0[j] + (high - left) * slope[j]
            lo, hi = int(round(min(a, b))), int(round(max(a, b)))
            if min(abs(abs(a - round(a)) - 0.5), abs(abs(b - round(b)) - 0.5)) < 1e-10:
                return None
            for y in range(lo, hi + 1):
                base = 4 * (y - bottom)
                p, q = a - y, b - y
                for z in (p, q):
                    if z > 0.5:
                        t = 1 + (0.5 - p) / (q - p)
                    elif z < -0.5:
                        t = 4 - (-0.5 - p) / (q - p)
                    elif count % 2 == 0:
                        t = z + 0.5
                    else:
                        t = 2.5 - z
                    ends[count] = base + t
                    count += 1
        order = np.argsort(ends[:count])
        top = 0
        for i in range(count):
            e = order[i]
            if i and ends[e] - ends[order[i - 1]] < 1e-10:
                return None
            if ends[e] < ends[e ^ 1]:
                stack[top] = e // 2
                top += 1
            else:
                top -= 1
                if stack[top] != e // 2:
                    hot[col, int(ends[e] / 4)] = True
    return hot


@njit(cache=True)
def _edges(y0, y1, left, right, bottom, hot):
    # each undirected edge once, in first segment and traversal order
    width, height = hot.shape
    x0 = int(round(left))
    done = set()
    ends = []
    for a, b in zip(y0, y1):
        prev = -1
        slope = (b - a) / (right - left)
        for col in range(width):
            x = x0 + col
            low = a + (max(left, x - 0.5) - left) * slope
            high = a + (min(right, x + 0.5) - left) * slope
            start, stop = int(round(low)), int(round(high))
            step = 1 if start <= stop else -1
            for y in range(start, stop + step, step):
                row = y - bottom
                if hot[col, row]:
                    node = col * height + row
                    if prev >= 0:
                        key = min(prev, node) * hot.size + max(prev, node)
                        if key not in done:
                            done.add(key)
                            ends.append(prev)
                            ends.append(node)
                    prev = node
    return np.asarray(ends)


def snap(P, grid):
    """common span, at most a quarter pixel of rise a column. None for the general noder."""
    if not (np.all(P[:, 0] == P[0, 0]) and np.all(P[:, 2] == P[0, 2])):
        return
    x, a, u, b = P.T / grid
    left, right = x[0], u[0]
    bottom = int(round(min(a.min(), b.min())))
    height = int(round(max(a.max(), b.max()))) - bottom + 1
    if not (2 <= right - left <= 4096 and height <= 128 and max(abs(left), abs(right), abs(bottom)) < 1e5
            and np.max(abs(a - b)) <= 0.25 * (right - left)):
        return
    if np.min(abs(P / grid % 1 - 0.5)) < 1e-10:
        return
    hot = _hot(a, b, left, right, bottom, height)
    if hot is not None:
        ids = _edges(a, b, left, right, bottom, hot)
        return np.column_stack((ids // height + round(left), ids % height + bottom)) * grid


@njit(cache=True)
def _masks(P, nodes, radius):
    bits = np.zeros((len(nodes), (len(P) + 7) // 8), np.uint8)
    for j, (a, b, c, d) in enumerate(P):
        dx, dy = c - a, d - b
        ll = dx * dx + dy * dy
        for i, (x, y) in enumerate(nodes):
            t = min(1., max(0., ((x - a) * dx + (y - b) * dy) / ll))
            ds = (a + t * dx - x) ** 2 + (b + t * dy - y) ** 2
            if abs(ds - radius ** 2) < 1e-9 * radius ** 2:
                return None
            if ds <= radius ** 2:
                bits[i, j // 8] |= 1 << (j % 8)
    return bits


def owners(P, nodes, edges, radius, order):
    """first tree hit for one object at one depth. keep the bits for the refit of surviving nodes."""
    bits = _masks(P[order], nodes, radius)
    if bits is None:
        return
    a, b = np.array(edges).T
    both = bits[a] & bits[b]
    i = (both != 0).argmax(axis=1)
    byte = both[np.arange(len(a)), i]
    if np.all(byte):
        first = i * 8 + np.log2(byte & -byte).astype(np.int64)
        return order[first], lambda e: order[np.flatnonzero(np.unpackbits(both[e], bitorder='little'))].tolist()
