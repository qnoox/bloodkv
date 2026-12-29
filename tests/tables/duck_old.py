"""Packs numbers with Chimp and Patas, which DuckDB still reads and no longer writes, and puts them into one of its files."""
import random
import struct

M = (1 << 64) - 1


def order(raw, bits):
    """The sum that every block begins with."""
    r = 5381
    for (x,) in struct.iter_unpack("<Q", raw):
        r ^= x * 0xBF58476D1CE4E5B9 & M
    return r


def ends(x, bits):
    """How many zeros a number begins and ends with."""
    return (bits - x.bit_length(), (x & -x).bit_length() - 1) if x else (bits, bits - 1)


def patas(v, bits):
    data, told = b"", b""
    for g in range(0, len(v), 1024):
        part = v[g:g + 1024]
        at, packed = 4 + len(data), []
        for i, x in enumerate(part):
            back = random.randint(1, min(i, 127)) if i else 0
            y = x ^ (part[i - back] if i else 0)
            lead, tail = ends(y, bits)
            size = (bits - lead - tail + 7) // 8 if y else 0
            if size == bits // 8:
                size, tail = (0, 0) if bits == 64 else (4, 0)
            packed.append(back << 9 | size << 6 | tail)
            data += (y >> tail).to_bytes(8, "little")[:size or (bits // 8 if tail < 8 else 0)]
        told = struct.pack("<%dH" % len(packed), *packed) + struct.pack("<I", at) + told
    if len(data) % 2:
        data += b"\0"
    return struct.pack("<I", 4 + len(data) + len(told)) + data + told


ZEROS = [0, 8, 12, 16, 18, 20, 22, 24]


def chimp(v, bits):
    down, told = [], b""

    def put(x, n):
        down.extend((x >> (n - 1 - i)) & 1 for i in range(n))

    for g in range(0, len(v), 1024):
        part = v[g:g + 1024]
        at = 4 + len(down) // 8
        flags, packed, leads, old = [], [], [], None
        put(part[0], bits)
        for i in range(1, len(part)):
            x = part[i]
            same = [j for j in range(max(0, i - 127), i) if part[j] == x]
            if same and random.random() < .9:
                flags.append(0)
                put(same[-1] % 128, 7)
                old = None
                continue
            y = x ^ part[i - 1]
            lead = max(k for k in range(8) if ZEROS[k] <= ends(y, bits)[0])
            if random.random() < .4:
                j = random.randint(max(0, i - 127), i - 1)
                z = x ^ part[j]
                a, b = ends(z, bits)
                k = max(k for k in range(8) if ZEROS[k] <= a)
                n = bits - ZEROS[k] - b
                if z and n < bits:
                    flags.append(1)
                    packed.append((j % 128) << 9 | k << 6 | n)
                    put(z >> b, n)
                    old = k
                    continue
            if old is not None and ZEROS[old] <= ends(y, bits)[0] and random.random() < .7:
                flags.append(2)
                put(y, bits - ZEROS[old])
                continue
            flags.append(3)
            leads.append(lead)
            put(y, bits - ZEROS[lead])
            old = lead
        while len(leads) % 8:
            leads.append(0)
        zeros = b"".join(sum(x << 3 * i for i, x in enumerate(leads[j:j + 8])).to_bytes(3, "little") for j in range(0, len(leads), 8))
        while len(flags) % 4:
            flags.append(0)
        marks = bytes(flags[j] << 6 | flags[j + 1] << 4 | flags[j + 2] << 2 | flags[j + 3] for j in range(0, len(flags), 4))
        one = marks + zeros + bytes([len(leads) // 8]) + struct.pack("<I", at)
        if (len(told) + len(one)) % 2:
            one = b"\0" + one
        told = struct.pack("<%dH" % len(packed), *packed) + one + told
    while len(down) % 16:
        down.append(0)
    data = bytes(int("".join(map(str, down[i:i + 8])), 2) for i in range(0, len(down), 8))
    return struct.pack("<I", 4 + len(data) + len(told)) + data + told


def put(path, codec, v, bits):
    """Puts `v` in place of the only column of the only table, which has to have as many rows, uncompressed."""
    d = bytearray(open(path, "rb").read())
    plain = b"".join(x.to_bytes(bits // 8, "little") for x in v)
    at = bytes(d).index(plain)
    seg = patas(v, bits) if codec == 9 else chimp(v, bits)
    assert len(seg) <= len(plain), (len(seg), len(plain))
    d[at:at + len(seg)] = seg
    mark = bytes(d).index(b"\xff\xff\x67\x00\x01\x68\x00")
    d[mark + 4] = codec
    size = 262144
    for p in (at, mark):
        b = 12288 + (p - 12288) // size * size
        d[b:b + 8] = struct.pack("<Q", order(bytes(d[b + 8:b + size]), 0))
    open(path, "wb").write(d)
