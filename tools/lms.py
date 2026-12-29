"""Readers for Nintendo LMS files: MSBT (messages) and MSBP (project: tags, attributes)."""

import struct


def _sections(data):
    if data[8:10] == b"\xfe\xff":
        e = ">"
    elif data[8:10] == b"\xff\xfe":
        e = "<"
    else:
        raise ValueError("bad LMS byte order mark")
    encoding = data[0x0C]
    count, = struct.unpack_from(e + "H", data, 0x0E)
    off = 0x20
    sections = {}
    for _ in range(count):
        magic = data[off:off + 4].decode("ascii")
        size, = struct.unpack_from(e + "I", data, off + 4)
        sections[magic] = data[off + 0x10:off + 0x10 + size]
        off += 0x10 + size
        off = (off + 15) & ~15
    return e, encoding, sections


def _labels(e, sec):
    """Hash-table label section (LBL1, ALB1, CLB1, SLB1). Returns {index: name}."""
    buckets, = struct.unpack_from(e + "I", sec, 0)
    out = {}
    for b in range(buckets):
        n, off = struct.unpack_from(e + "II", sec, 4 + b * 8)
        for _ in range(n):
            ln = sec[off]
            name = sec[off + 1:off + 1 + ln].decode("ascii")
            idx, = struct.unpack_from(e + "I", sec, off + 1 + ln)
            out[idx] = name
            off += 1 + ln + 4
    return out


def _cstr(sec, off):
    return sec[off:sec.index(b"\0", off)].decode("ascii")


class Msbp:
    """Tag and attribute definitions. Tag names come as (group_name, tag_name, [param names])."""

    def __init__(self, data):
        e, _enc, s = _sections(data)
        self.e = e
        self.sections = s
        self.groups = {}       # group_id -> name
        self.tags = {}         # (group_id, type_id) -> (name, [param_index])
        self.params = []       # [(type, name, [list items])]
        self.list_items = []
        self.attributes = []   # [(name, type, offset, list_index)]
        self.attribute_lists = []
        if "TGL2" in s:
            self.list_items = self._name_table(s["TGL2"], 0)
        if "TGP2" in s:
            self._read_params(s["TGP2"])
        tag_defs = self._read_tags(s["TAG2"]) if "TAG2" in s else []
        if "TGG2" in s:
            self._read_groups(s["TGG2"], tag_defs)
        if "ATI2" in s:
            self._read_attributes(s)

    def _offsets(self, sec):
        count, = struct.unpack_from(self.e + "H", sec, 0)
        return [struct.unpack_from(self.e + "I", sec, 4 + i * 4)[0] for i in range(count)]

    def _name_table(self, sec, _skip):
        return [_cstr(sec, off) for off in self._offsets(sec)]

    def _read_params(self, sec):
        for off in self._offsets(sec):
            ptype = sec[off]
            if ptype == 9:
                n, = struct.unpack_from(self.e + "H", sec, off + 2)
                items = [struct.unpack_from(self.e + "H", sec, off + 4 + i * 2)[0] for i in range(n)]
                name = _cstr(sec, off + 4 + n * 2)
                self.params.append((ptype, name, [self.list_items[i] for i in items]))
            else:
                self.params.append((ptype, _cstr(sec, off + 1), []))

    def _read_tags(self, sec):
        out = []
        for off in self._offsets(sec):
            n, = struct.unpack_from(self.e + "H", sec, off)
            pidx = [struct.unpack_from(self.e + "H", sec, off + 2 + i * 2)[0] for i in range(n)]
            out.append((_cstr(sec, off + 2 + n * 2), pidx))
        return out

    def _read_groups(self, sec, tag_defs):
        for gid, off in enumerate(self._offsets(sec)):
            # MSBP v3: u16 tag_count, u16 tag_index[...], name; group id is the entry index
            n, = struct.unpack_from(self.e + "H", sec, off)
            tidx = [struct.unpack_from(self.e + "H", sec, off + 2 + i * 2)[0] for i in range(n)]
            name = _cstr(sec, off + 2 + n * 2)
            self.groups[gid] = name
            for type_id, t in enumerate(tidx):
                self.tags[(gid, type_id)] = tag_defs[t]

    def _read_attributes(self, s):
        sec = s["ATI2"]
        count, = struct.unpack_from(self.e + "I", sec, 0)
        names = _labels(self.e, s["ALB1"]) if "ALB1" in s else {}
        for i in range(count):
            atype, _pad, list_idx, off = struct.unpack_from(self.e + "BBHI", sec, 4 + i * 8)
            self.attributes.append((names.get(i, "attr%d" % i), atype, off, list_idx))
        if "ALI2" in s:
            sec = s["ALI2"]
            count, = struct.unpack_from(self.e + "I", sec, 0)
            for i in range(count):
                loff, = struct.unpack_from(self.e + "I", sec, 4 + i * 4)
                n, = struct.unpack_from(self.e + "I", sec, loff)
                items = []
                for j in range(n):
                    so, = struct.unpack_from(self.e + "I", sec, loff + 4 + j * 4)
                    items.append(_cstr(sec, loff + so))
                self.attribute_lists.append(items)

    def tag_name(self, group, type_id):
        g = self.groups.get(group, "g%d" % group)
        t = self.tags.get((group, type_id))
        return "%s.%s" % (g, t[0] if t else "t%d" % type_id)


class Msbt:
    """Messages as a list of dicts: label, index, attr (raw bytes), tokens."""

    def __init__(self, data):
        e, enc, s = _sections(data)
        self.e = e
        if enc != 1:
            raise ValueError("only UTF-16 MSBT supported, got encoding %d" % enc)
        labels = _labels(e, s["LBL1"])
        attrs = []
        if "ATR1" in s:
            sec = s["ATR1"]
            n, size = struct.unpack_from(e + "II", sec, 0)
            attrs = [sec[8 + i * size:8 + (i + 1) * size] for i in range(n)]
            self.attr_section = sec
        else:
            self.attr_section = b""
        sec = s["TXT2"]
        n, = struct.unpack_from(e + "I", sec, 0)
        offs = [struct.unpack_from(e + "I", sec, 4 + i * 4)[0] for i in range(n)] + [len(sec)]
        self.messages = []
        for i in range(n):
            raw = sec[offs[i]:offs[i + 1]]
            self.messages.append({
                "index": i,
                "label": labels.get(i, ""),
                "attr": attrs[i] if i < len(attrs) else b"",
                "tokens": self._tokens(raw),
            })

    def _tokens(self, raw):
        """Split UTF-16 text into ('text', str) and ('tag', group, type, params) / ('end', group, type)."""
        e = self.e
        out, buf, i = [], [], 0
        u16 = lambda o: struct.unpack_from(e + "H", raw, o)[0]
        while i + 1 < len(raw):
            c = u16(i)
            if c == 0x0E:
                if buf:
                    out.append(("text", "".join(buf)))
                    buf = []
                group, type_id, psize = u16(i + 2), u16(i + 4), u16(i + 6)
                out.append(("tag", group, type_id, raw[i + 8:i + 8 + psize]))
                i += 8 + psize
            elif c == 0x0F:
                if buf:
                    out.append(("text", "".join(buf)))
                    buf = []
                out.append(("end", u16(i + 2), u16(i + 4)))
                i += 6
            elif c == 0:
                break
            else:
                buf.append(chr(c))
                i += 2
        if buf:
            out.append(("text", "".join(buf)))
        return out
