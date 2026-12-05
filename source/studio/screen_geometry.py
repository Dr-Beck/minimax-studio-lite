"""Geometry shared by the screen compositor and its editable timeline.

Coordinates are normalised to the background frame. Screen corners are in
clockwise order: top-left, top-right, bottom-right, bottom-left.
"""
import copy
import math

from .storage import StudioError


def validate_keyframes(rows, duration, *, corners=False):
    if not isinstance(rows, list) or not rows or len(rows) > 128:
        raise StudioError('Укажите от 1 до 128 ключевых кадров.')
    count = None
    previous = -1.0
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'time', 'polygon'}:
            raise StudioError('Ключевой кадр должен содержать time и polygon.')
        t, points = row['time'], row['polygon']
        if type(t) not in (int, float) or not math.isfinite(t) or t < 0 or not previous < t <= duration:
            raise StudioError('Время ключевых кадров должно возрастать в пределах заставки.')
        if not isinstance(points, list) or not (len(points) == 4 if corners else 3 <= len(points) <= 64):
            raise StudioError('Укажите четыре угла экрана или полигон перекрытия.')
        if count is not None and len(points) != count:
            raise StudioError('Число точек должно быть одинаковым на всех ключевых кадрах.')
        if any(not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in p) for p in points):
            raise StudioError('Координаты должны быть конечными числами; за границами кадра допускаются значения меньше 0 и больше 1.')
        area = sum(points[i][0] * points[(i + 1) % len(points)][1] - points[(i + 1) % len(points)][0] * points[i][1] for i in range(len(points))) / 2
        if abs(area) < 0.0001:
            raise StudioError('Полигон должен иметь площадь.')
        if corners:
            crosses = []
            for i in range(4):
                a, b, c = points[i], points[(i + 1) % 4], points[(i + 2) % 4]
                crosses.append((b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]))
            if any(v <= 1e-8 for v in crosses):
                raise StudioError('Углы экрана должны идти по часовой стрелке без пересечений.')
        count, previous = len(points), t
    if corners:
        # Even two valid convex endpoints can fold during linear interpolation.
        # Each successive edge cross product is quadratic in the interpolation
        # fraction, so checking its endpoints and interior minimum is exact.
        for left, right in zip(rows, rows[1:]):
            for i in range(4):
                def cross(u):
                    p = [[a+(b-a)*u for a, b in zip(x, y)] for x, y in zip(left['polygon'], right['polygon'])]
                    a, b, c = p[i], p[(i+1)%4], p[(i+2)%4]
                    return (b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])
                c, mid, end = cross(0), cross(.5), cross(1)
                a = 2*(end+c-2*mid)
                b = end-c-a
                if a > 0:
                    minimum_at = -b/(2*a)
                    if 0 < minimum_at < 1 and cross(minimum_at) <= 1e-8:
                        raise StudioError('Между ключевыми кадрами экран складывается. Добавьте промежуточное положение углов.')
    return copy.deepcopy(rows)


def interpolate(rows, time):
    """Linear interpolation with endpoint hold, without mutating the keys."""
    if time <= rows[0]['time']:
        return copy.deepcopy(rows[0]['polygon'])
    for a, b in zip(rows, rows[1:]):
        if time <= b['time']:
            u = (time - a['time']) / (b['time'] - a['time'])
            return [[x + (z-x)*u for x, z in zip(p, q)] for p, q in zip(a['polygon'], b['polygon'])]
    return copy.deepcopy(rows[-1]['polygon'])


def coordinate_expression(rows, vertex, axis, clock='T'):
    """FFmpeg expression for the same interpolation, using seconds in clock."""
    def num(value):
        return format(value, '.15g')
    expression = num(rows[-1]['polygon'][vertex][axis])
    for a, b in reversed(list(zip(rows, rows[1:]))):
        start, end = num(a['time']), num(b['time'])
        v0, v1 = num(a['polygon'][vertex][axis]), num(b['polygon'][vertex][axis])
        line = f'({v0}+({v1}-{v0})*({clock}-{start})/({end}-{start}))'
        expression = f'if(lt({clock},{end}),{line},{expression})'
    return f'if(lt({clock},{num(rows[0]["time"])}),{num(rows[0]["polygon"][vertex][axis])},{expression})'


def perspective_filter(rows, fps, start=0):
    """Project a frame onto the screen; perspective uses input frame number ``in``."""
    clock = f'(in/({fps})+({start}))'
    parts = []
    # FFmpeg uses TL, TR, BL, BR; the editor uses clockwise TL, TR, BR, BL.
    for destination, vertex in enumerate((0, 1, 3, 2)):
        for axis, dimension in enumerate(('W', 'H')):
            value = coordinate_expression(rows, vertex, axis, clock)
            parts.append(f"{'xy'[axis]}{destination}='{dimension}*({value})'")
    return 'perspective=' + ':'.join(parts) + ':sense=destination:eval=frame'


def polygon_expression(rows, clock='T'):
    """Even-odd rasterisation, including concave foreground polygons."""
    coords = [[f'({coordinate_expression(rows, i, axis, clock)}*{"WH"[axis]})'
               for axis in (0, 1)] for i in range(len(rows[0]['polygon']))]
    edges = []
    for i, (x1, y1) in enumerate(coords):
        x2, y2 = coords[(i + 1) % len(coords)]
        # A horizontal edge never crosses a scan line; the extra term avoids
        # division by zero even in an expression evaluator without lazy if().
        crossing = f'lt(X,({x2}-{x1})*(Y-{y1})/(({y2}-{y1})+eq({y2},{y1}))+{x1})'
        edges.append(f'((1-eq(gt({y1},Y),gt({y2},Y)))*{crossing})')
    return 'mod(' + '+'.join(edges) + ',2)'


def mask_filter(screen, occlusion, fps, start=0, occlusion_start=0, occlusion_end=None):
    """Alpha for the screen minus the union of animated foreground tracks."""
    clock = f'(N/({fps})+({start}))'
    screen_mask = polygon_expression(screen, clock)
    tracks = ([occlusion] if occlusion and isinstance(occlusion[0], dict) else occlusion) or []
    foreground = '1-(' + '*'.join(f'(1-({polygon_expression(track, clock)}))' for track in tracks) + ')' if tracks else '0'
    if tracks:
        foreground = f'({foreground})*gte({clock},{occlusion_start})'
        if occlusion_end is not None:
            foreground += f'*lt({clock},{occlusion_end})'
    return f"format=gray,geq=lum='255*({screen_mask})*(1-({foreground}))'"
