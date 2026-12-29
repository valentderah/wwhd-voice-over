"""Readers for the Wind Waker HD container formats: SARC, Yaz0, RARC."""

import struct


def read_sarc(data):
    """Return {name: bytes} for a big- or little-endian SARC archive."""
    if data[:4] != b"SARC":
        raise ValueError("not a SARC archive")
    bom = data[6:8]
    e = ">" if bom == b"\xfe\xff" else "<"
    header_size, = struct.unpack_from(e + "H", data, 4)
    data_offset, = struct.unpack_from(e + "I", data, 0x0C)
    sfat = header_size
    if data[sfat:sfat + 4] != b"SFAT":
        raise ValueError("missing SFAT")
    sfat_header_size, node_count = struct.unpack_from(e + "HH", data, sfat + 4)
    nodes = []
    for i in range(node_count):
        off = sfat + sfat_header_size + i * 0x10
        name_hash, attrs, start, end = struct.unpack_from(e + "IIII", data, off)
        nodes.append((attrs, start, end))
    sfnt = sfat + sfat_header_size + node_count * 0x10
    if data[sfnt:sfnt + 4] != b"SFNT":
        raise ValueError("missing SFNT")
    sfnt_header_size, = struct.unpack_from(e + "H", data, sfnt + 4)
    names_start = sfnt + sfnt_header_size
    files = {}
    for attrs, start, end in nodes:
        if attrs & 0x01000000:
            name_off = names_start + (attrs & 0xFFFF) * 4
            name_end = data.index(b"\0", name_off)
            name = data[name_off:name_end].decode("utf-8")
        else:
            name = "unnamed_%08x" % start
        files[name] = data[data_offset + start:data_offset + end]
    return files


def yaz0_decompress(data):
    if data[:4] != b"Yaz0":
        raise ValueError("not Yaz0")
    size, = struct.unpack_from(">I", data, 4)
    out = bytearray(size)
    src, dst = 16, 0
    while dst < size:
        code = data[src]
        src += 1
        for bit in range(7, -1, -1):
            if dst >= size:
                break
            if code & (1 << bit):
                out[dst] = data[src]
                src += 1
                dst += 1
            else:
                b1, b2 = data[src], data[src + 1]
                src += 2
                dist = ((b1 & 0x0F) << 8 | b2) + 1
                n = b1 >> 4
                if n == 0:
                    n = data[src] + 0x12
                    src += 1
                else:
                    n += 2
                for _ in range(n):
                    out[dst] = out[dst - dist]
                    dst += 1
    return bytes(out)


def maybe_decompress(data):
    return yaz0_decompress(data) if data[:4] == b"Yaz0" else data


def read_rarc(data):
    """Return {path: bytes} for a RARC archive (big-endian)."""
    if data[:4] != b"RARC":
        raise ValueError("not a RARC archive")
    data_header_off = 0x20
    (num_nodes, node_list_off, num_entries, entry_list_off,
     string_table_size, string_table_off) = struct.unpack_from(">IIIIII", data, data_header_off)
    node_list_off += data_header_off
    entry_list_off += data_header_off
    string_table_off += data_header_off
    file_data_off, = struct.unpack_from(">I", data, 0x0C)
    file_data_off += 0x20

    def name_at(off):
        start = string_table_off + off
        return data[start:data.index(b"\0", start)].decode("shift_jis")

    nodes = []
    for i in range(num_nodes):
        off = node_list_off + i * 0x10
        _type, name_off, _hash, n_entries, first = struct.unpack_from(">4sIHHI", data, off)
        nodes.append((name_at(name_off), n_entries, first))

    files = {}

    def walk(node_index, prefix):
        name, n_entries, first = nodes[node_index]
        for j in range(first, first + n_entries):
            off = entry_list_off + j * 0x14
            _id, _hash, type_and_name, data_off_or_node, size = struct.unpack_from(">HHIII", data, off)
            etype = type_and_name >> 24
            ename = name_at(type_and_name & 0xFFFFFF)
            if ename in (".", ".."):
                continue
            if etype & 0x02:
                walk(data_off_or_node, prefix + ename + "/")
            else:
                start = file_data_off + data_off_or_node
                files[prefix + ename] = data[start:start + size]

    walk(0, nodes[0][0] + "/")
    return files
