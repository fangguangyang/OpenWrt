"""Set the M28C PWM fan curve in the device tree embedded in ImageBuilder's FIT."""

import hashlib
import struct
import zlib


FAN = '/pwm-fan'
THERMAL = '/thermal-zones/soc-thermal'
TRIPS = ('passive', 'active', 'warm', 'hot')
TEMPERATURES = (55000, 60000, 65000, 70000)
PWM_LEVELS = (0, 100, 150, 200, 255)
PWM_PERIOD_NS = 50000


def fdt_properties(blob):
    """Locate FDT properties so fixed-width edits preserve the original blob layout."""
    if len(blob) < 40:
        raise ValueError('Truncated device tree header')
    magic, size, tree, strings, _, version, _, _, strings_size, tree_size = struct.unpack_from('>10I', blob)
    tree_end, strings_end = tree + tree_size, strings + strings_size
    if magic != 0xd00dfeed or version != 17 or not 40 <= tree < tree_end <= strings <= strings_end <= size <= len(blob):
        raise ValueError('Unsupported device tree layout')

    nodes = {}
    stack = []
    while tree + 4 <= tree_end:
        token, = struct.unpack_from('>I', blob, tree)
        tree += 4
        if token == 1:  # FDT_BEGIN_NODE
            end = blob.index(0, tree, tree_end)
            stack.append(blob[tree:end].decode('ascii'))
            nodes['/'.join(stack) or '/'] = {}
            tree = (end + 4) & ~3
        elif token == 2 and stack:  # FDT_END_NODE
            stack.pop()
        elif token == 3 and stack and tree + 8 <= tree_end:  # FDT_PROP
            length, offset = struct.unpack_from('>II', blob, tree)
            start = tree + 8
            end = start + length
            if end > tree_end or offset >= strings_size:
                raise ValueError('Invalid device tree property')
            name = blob[strings + offset:blob.index(0, strings + offset, strings_end)].decode('ascii')
            nodes['/'.join(stack) or '/'][name] = slice(start, end)
            tree = (end + 3) & ~3
        elif token == 4:  # FDT_NOP
            continue
        elif token == 9 and not stack:  # FDT_END
            return nodes
        else:
            break
    raise ValueError('Invalid device tree structure')


def cells(values):
    return struct.pack(f'>{len(values)}I', *values)


def replace_property(blob, location, value):
    if location.stop - location.start != len(value):
        raise ValueError('Unexpected width of device tree property')
    blob[location] = value


def patch_dtb(dtb):
    nodes = fdt_properties(dtb)
    if b'widora,mangopi-m28c' not in dtb[nodes['/']['compatible']].split(b'\0'):
        raise ValueError('FIT device tree is not for Widora MangoPi M28C')
    fan = nodes[FAN]
    if dtb[fan['compatible']] != b'pwm-fan\0':
        raise ValueError('Unexpected M28C fan driver')

    fan_handle, = struct.unpack('>I', dtb[fan['phandle']])
    for stage, (name, temperature) in enumerate(zip(TRIPS, TEMPERATURES), start=1):
        trip = nodes[f'{THERMAL}/trips/trip-cpu-{name}']
        mapping = nodes[f'{THERMAL}/cooling-maps/map-cpu-{name}']
        device, minimum, maximum = struct.unpack('>3I', dtb[mapping['cooling-device']])
        lower = (0, 0xffffffff) if stage == 1 else (stage - 1,)
        upper = (4, 0xffffffff) if stage == 4 else (stage,)
        if (dtb[trip['type']] != b'active\0' or dtb[mapping['trip']] != dtb[trip['phandle']]
                or device != fan_handle or minimum not in lower or maximum not in upper):
            raise ValueError(f'Unexpected M28C fan cooling map for stage {stage}')
        replace_property(dtb, trip['temperature'], cells((temperature,)))
        # Use the same boundaries while heating and cooling, including fan stop at 55°C.
        replace_property(dtb, trip['hysteresis'], cells((0,)))

    pwms = fan['pwms']
    controller, channel, _, flags = struct.unpack('>4I', dtb[pwms])
    replace_property(dtb, pwms, cells((controller, channel, PWM_PERIOD_NS, flags)))
    replace_property(dtb, fan['cooling-levels'], cells(PWM_LEVELS))


def fit_digest(algo, data):
    if algo == b'crc32\0':
        return cells((zlib.crc32(data),))
    if algo == b'sha1\0':
        return hashlib.sha1(data).digest()
    if algo == b'sha256\0':
        return hashlib.sha256(data).digest()
    raise ValueError(f'Unsupported FIT hash algorithm: {algo!r}')


def patch_kernel_fit(kernel):
    data = bytearray(kernel.read_bytes())
    try:
        nodes = fdt_properties(data)
        if any(node.rsplit('/', 1)[-1].startswith('signature') for node in nodes):
            raise ValueError('Cannot change a signed FIT')
        config = data[nodes['/configurations']['default']].rstrip(b'\0').decode('ascii')
        fdt = data[nodes[f'/configurations/{config}']['fdt']].rstrip(b'\0').decode('ascii')
        image_path = f'/images/{fdt}'
        image = nodes[image_path]
        if data[image['type']] != b'flat_dt\0' or data[image['compression']] != b'none\0':
            raise ValueError('Expected an uncompressed device tree in the M28C FIT')
        original = data[image['data']]
        dtb = original.copy()
        patch_dtb(dtb)

        hashes = [props for node, props in nodes.items() if node.rpartition('/')[0] == image_path]
        if not hashes:
            raise ValueError('Missing FIT device tree hashes')
        for props in hashes:
            algo = bytes(data[props['algo']])
            if data[props['value']] != fit_digest(algo, original):
                raise ValueError(f'Invalid original FIT device tree hash: {algo!r}')
            replace_property(data, props['value'], fit_digest(algo, dtb))
        replace_property(data, image['data'], dtb)
    except (KeyError, ValueError, struct.error) as error:
        raise ValueError(f'Cannot adapt {kernel.name} for the M28C PWM curve: {error}') from error

    kernel.write_bytes(data)
    levels = '/'.join(str(level) for level in PWM_LEVELS)
    trips = '/'.join(str(temp // 1000) for temp in TEMPERATURES)
    print(f'M28C PWM fan: 20 kHz, levels {levels}, trips {trips} °C, zero hysteresis')
