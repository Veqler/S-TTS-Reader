"""Repair the package of a Scaleform class reference in an existing AVM2 pool."""
import struct
import zlib
from pathlib import Path

def uint(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)

def abc(data, start):
    i = start + 4
    def read():
        nonlocal i
        value = 0
        for shift in range(0,35,7):
            byte = data[i]
            i += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        return value
    def entries():
        return range(1,read())
    for _ in range(2):
        for j in entries(): read()
    doubles=entries()
    i += len(doubles)*8
    strings=[b""]
    for j in entries():
        length=read()
        strings.append(data[i:i+length])
        i += length
    ns=[None]
    for j in entries():
        kind=data[i]
        i+=1
        ns.append((kind,strings[read()]))
    sets=[()]
    for j in entries():
        sets.append(tuple(read() for _ in range(read())))
    changes=[]
    for j in entries():
        pos=i
        kind=data[i]
        i+=1
        if kind in (7,13):
            space,name=read(),read()
        elif kind in (9,14):
            name,group=read(),read()
            if strings[name]==b"Extensions" and kind==9:
                scopes=[ns[k] for k in sets[group]]
                if (22,b"scaleform.gfx") not in scopes:
                    target=ns.index((22,b"scaleform.gfx"))
                    changes.append((pos,i,b"\x07"+uint(target)+uint(name)))
        elif kind in (15,16,27,28): read()
        elif kind in (17,18): pass
        elif kind==29:
            read()
            for _ in range(read()): read()
        else: raise ValueError(kind)
    for begin,end,replacement in reversed(changes):
        data=data[:begin]+replacement+data[end:]
    return data,len(changes)

def patch(src,dst):
    raw=src.read_bytes()
    body=zlib.decompress(raw[8:]) if raw[:3]==b"CWS" else raw[8:]
    i=(5+4*(body[0]>>3)+7)//8+4
    out=bytearray(body[:i])
    total=0
    while i<len(body):
        begin=i
        h=struct.unpack_from("<H",body,i)[0]
        i+=2
        code,size=h>>6,h&63
        if size==63:
            size=struct.unpack_from("<I",body,i)[0]
            i+=4
        payload=body[i:i+size]
        i+=size
        if code==82:
            payload,count=abc(payload,payload.index(0,4)+1)
            total+=count
            if count:
                out.extend(struct.pack("<HI",(code<<6)|63,len(payload))+payload)
                continue
        out.extend(body[begin:i])
    if dst:
        assert total==1,(src,total)
        dst.write_bytes(raw[:4]+struct.pack("<I",8+len(out))+(zlib.compress(out) if raw[:3]==b"CWS" else out))
    return total

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("output must be a separate file")
    patch(args.input, args.output)
