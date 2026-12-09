#!/usr/bin/env python3
"""LDRXN Boost by Gear — ME7.5 1 MiB manual, BENCH prototype.
Derived from MapSwitch_ME7_V4_5.11.2026.py / V2 structural LDR pair and XDF.
No MultiMap bank variable, cruise/tach patch, RAM allocation or DSG support.
Hardware and full C167 ABI validation remain required. Never flash this output as-is.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, re, struct, sys, io, os, shutil, subprocess, tempfile, builtins
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

VERSION = '0.8-windows-bench'
# V08 marker retained: V0.9 does not change the binary patch format.
SIZE = 0x100000
FLASH = 0x800000
MARK = b'LDRXN_BBG_MANUAL_V08\x00'
V06_MARK = b'LDRXN_BBG_MANUAL_V06\x00'
V03_MARK = b'LDRXN_BBG_MANUAL_V03\x00'
V02_MARK = b'LDRXN_BBG_MANUAL_V02\x00'
OLD_MARK = b'LDRXN_BBG_MANUAL_V01\x00'

class BBGError(RuntimeError): pass

def need(condition, message):
    if not condition: raise BBGError(message)

def u16(x): return struct.pack('<H', x)
def read16(b,p): return struct.unpack_from('<H', b,p)[0]
def hx(x): return f'0x{x:06X}'
def sha(b): return hashlib.sha256(b).hexdigest()
def words(b,p,n): return struct.unpack_from('<'+'H'*n,b,p)
def far(op,off):
    need(0 <= off < SIZE and off%2==0, 'Invalid FLASH code offset')
    a=FLASH+off
    return bytes([op,a>>16])+u16(a&0xFFFF)

def ptr(off):
    return (FLASH+off)&0x3FFF,(FLASH+off)>>14

@dataclass(frozen=True)
class Curve:
    header:int
    count:int
    @property
    def axis(self): return self.header+2
    @property
    def data(self): return self.axis+2*self.count
    @property
    def size(self): return 2+4*self.count

@dataclass(frozen=True)
class Pair:
    normal:Curve
    knock:Curve
    hooks:tuple[int,int]
    lookup:int
    call:bytes
    rpm_operand:int
    layout:str

@dataclass(frozen=True)
class Ecu:
    gear:int
    rpm:int
    identity:dict


def parse_ecu(path,b):
    text=path.read_text(encoding='latin-1')
    identity={}
    for key in ('HWNumber','SWNumber','PartNumber','SWVersion'):
        m=re.search(r'^\s*'+key+r'\s*=\s*\{([^}]+)\}',text,re.M)
        need(m is not None, f'.ecu missing {key}')
        identity[key]=m[1].strip()
        if key!='SWVersion':
            need(identity[key].encode('ascii') in b, f'.ecu/BIN identity mismatch: {key}')
    # ME7Info column format. Remove comments only after extracting fields.
    def measurement(name):
        lines=re.findall(r'^\s*'+re.escape(name)+r'\s*,([^\r\n]+)',text,re.I|re.M)
        need(len(lines)==1, f'.ecu: expected one {name}, found {len(lines)}')
        fields=re.sub(r'\{[^}]*\}','{}',lines[0]).split(',')
        need(len(fields)>=9,f'.ecu: invalid {name} row')
        return (int(fields[1].strip(),16),int(fields[2]),int(fields[3],16),
                int(fields[5]),int(fields[6]),float(fields[7]),float(fields[8]))
    g=measurement('gangi'); n=measurement('nmot_w')
    need(g[1:]==(1,0,0,0,1.0,0.0),'.ecu: gangi must be unsigned unmasked BYTE, factor 1')
    need(0x380000<=g[0]<0x390000,'.ecu: unsupported gangi address range')
    need(n[1:]==(2,0,0,0,0.25,0.0),'.ecu: unsupported nmot_w format')
    need(0xF000<=n[0]<=0xFFFE and n[0]%2==0,'.ecu: this build requires internal direct nmot_w')
    return Ecu(g[0],n[0],identity)


def get_curve(b,h):
    if not (0<=h<=len(b)-66 and h%2==0): return None
    # Both original source implementations recognize this 16-WORD geometry.
    n=read16(b,h)
    if n!=16: return None
    c=Curve(h,n)
    x=words(b,c.axis,n); z=words(b,c.data,n)
    if not all(a<b for a,b in zip(x,x[1:])): return None
    if x[-1]>48000 or x[-1]<8000: return None
    if all(v==0 for v in z) or any(v==0xFFFF for v in z): return None
    if (h&0x3FFF)+c.size>0x4000: return None
    return c


def locate(b,e,manual_normal=None,manual_knock=None):
    # V4 paired C167 pointer setup, both known inter-call layouts. No map addresses hard-coded.
    pat=re.compile(rb'\xE6\xFC(..)\xE6\xFD(..)\xF2\xFE(..)\xDA\x82(..)',re.S)
    hits={m.start():m for m in pat.finditer(b) if not m.start()%2}
    pairs=[]
    for at,m in hits.items():
        for gap in (20,26):
            q=hits.get(at+gap)
            if q is None or m[3]!=q[3] or read16(m[3],0)!=e.rpm or m[4]!=q[4]: continue
            def decode(x): return read16(x[1],0)+read16(x[2],0)*0x4000-FLASH
            zk=get_curve(b,decode(m)); normal=get_curve(b,decode(q))
            if not zk or not normal or abs(zk.header-normal.header)<66: continue
            # Auto requires adjacent curves. Two explicitly supplied addresses
            # can identify non-adjacent curves, but only in a supported code pair.
            if abs(zk.header-normal.header)!=66 and (manual_normal is None or manual_knock is None): continue
            if manual_normal is not None and normal.data!=manual_normal: continue
            if manual_knock is not None and zk.data!=manual_knock: continue
            between=b[at+16:at+gap]; after=at+gap+16
            if gap==20:
                if between[:3]!=b'\xF0\x94\x0D' or b[after:after+2]!=b'\xF0\x94': continue
                if at+20+2*int.from_bytes(between[3:4],'little',signed=True)!=after+2: continue
            else:
                if not (between[:2]==b'\xD7\x40' and between[4:6]==b'\xF6\xF4' and between[8:]==b'\x0D\x0C'): continue
                if b[after:after+8]!=between[:8]: continue
            dest=0x20000+read16(m[4],0)
            if dest%2 or not (0x20000<=dest<=0x2FFF0) or b[dest:dest+16] in (b'\xff'*16,b'\0'*16): continue
            pairs.append(Pair(normal,zk,(at+12,at+gap+12),dest,bytes(m[0][-4:]),e.rpm,f'paired-{gap}'))
    need(len(pairs)==1, f'LDRXN/LDRXNZK: expected one supported executable pair; found {len(pairs)}. Other layouts need disassembly.')
    p=pairs[0]
    # Refuse repeated executable pointer setups for either stock curve.
    for c in (p.normal,p.knock):
        o,pg=ptr(c.header)
        sig=b'\xe6\xfc'+u16(o)+b'\xe6\xfd'+u16(pg)+b'\xf2\xfe'
        refs=[m.start() for m in re.finditer(re.escape(sig),b) if m.start()%2==0 and b[m.start()+12:m.start()+13]==b'\xda']
        need(len(refs)==1, f'Multiple/absent executable references to {hx(c.header)}: {len(refs)}')
    return p


MAP_XML = {'LDRXN': '<?xml version="1.0" encoding="UTF-8"?>\n<map xmlns="http://prj-tuning.com/mapdef" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n\txsi:schemaLocation="http://prj-tuning.com/mapdef mapdef.xsd ">\n\t<id>LDRXN</id>\n\t<afterRowAxis>true</afterRowAxis>\n\t<conversion>\n\t\t<factor>0.023438</factor>\n\t\t<width>2</width>\n\t\t<endianness>LoHi</endianness>\n\t</conversion>\n\t<rowAxis>\n\t\t<id>LDRXN_ROWAXIS</id>\n\t</rowAxis>\n</map>', 'LDRXN_ROWAXIS': '<?xml version="1.0" encoding="UTF-8"?>\n<map xmlns="http://prj-tuning.com/mapdef" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n\txsi:schemaLocation="http://prj-tuning.com/mapdef mapdef.xsd ">\n\t<id>LDRXN_ROWAXIS</id>\n\t<pattern>0D XX C2 F4 XX XX 5C 84 88 40 E6 FC MMXX XX E6 FD XX XX XX50 E6 F9 FF FF</pattern>\n\t<address>\n\t\t<dppOffset>4</dppOffset>\n\t</address>\n\t<conversion>\n\t\t<factor>0.25</factor>\n\t\t<width>2</width>\n\t\t<endianness>LoHi</endianness>\n\t</conversion>\n</map>', 'LDRXNZK': '<?xml version="1.0" encoding="UTF-8"?>\n<map xmlns="http://prj-tuning.com/mapdef" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n\txsi:schemaLocation="http://prj-tuning.com/mapdef mapdef.xsd ">\n\t<id>LDRXNZK</id>\n\t<afterRowAxis>true</afterRowAxis>\n\t<conversion>\n\t\t<factor>0.023438</factor>\n\t\t<width>2</width>\n\t\t<endianness>LoHi</endianness>\n\t</conversion>\n\t<rowAxis>\n\t\t<id>LDRXNZK_ROWAXIS</id>\n\t</rowAxis>\n</map>', 'LDRXNZK_ROWAXIS': '<?xml version="1.0" encoding="UTF-8"?>\n<map xmlns="http://prj-tuning.com/mapdef" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n\txsi:schemaLocation="http://prj-tuning.com/mapdef mapdef.xsd ">\n\t<id>LDRXNZK_ROWAXIS</id>\n\t<pattern>9A XX XX XX C2 F4 XX XX 5C 84 88 40 E6 FC MMXX XX E6 FD XX XX</pattern>\n\t<address>\n\t\t<dppOffset>4</dppOffset>\n\t</address>\n\t<conversion>\n\t\t<factor>0.25</factor>\n\t\t<width>2</width>\n\t\t<endianness>LoHi</endianness>\n\t</conversion>\n</map>'}
AXIS_XML = MAP_XML['LDRXN_ROWAXIS']

def check_axis_xml(b,p,xml_text=AXIS_XML,required=False, name="LDRXN"):
    """PRJ Audi XML marker is the pointer WORD, dppOffset is relative to marker.
    XX50 is 0..50 arbitrary bytes, not hex 0x50. XML corroborates the
    executable pair; it never replaces the stricter hook validation.
    """
    need(name in ("LDRXN", "LDRXNZK"), "Unexpected map name")
    expected = p.normal if name == "LDRXN" else p.knock
    ns={'m':'http://prj-tuning.com/mapdef'}
    root=ET.fromstring(xml_text)
    need(root.findtext('m:id',namespaces=ns)==name+'_ROWAXIS','Unexpected axis XML id for '+name)
    need(root.findtext('m:conversion/m:width',namespaces=ns)=='2' and root.findtext('m:conversion/m:endianness',namespaces=ns)=='LoHi' and float(root.findtext('m:conversion/m:factor',namespaces=ns))==0.25,'Unsupported axis XML conversion')
    off=int(root.findtext('m:address/m:dppOffset',namespaces=ns))
    need(off==4,'Unsupported axis XML dppOffset')
    tokens=root.findtext('m:pattern',namespaces=ns).split(); parts=[]; marks=0
    for token in tokens:
        if token.startswith('MM'):
            marks+=1;parts.append(b'(?P<marker>)');token=token[2:]
        if token=='XX':parts.append(b'.')
        elif re.fullmatch(r'XX[0-9]+',token):
            width=int(token[2:]);need(width<=256,'XML wildcard too long');parts.append(f'.{{0,{width}}}?'.encode())
        else:
            need(re.fullmatch(r'[0-9A-Fa-f]{2}',token),'Unsupported XML token '+token)
            parts.append(re.escape(bytes.fromhex(token)))
    need(marks==1,'XML requires exactly one MM marker')
    pat=re.compile(b'(?='+b''.join(parts)+b')',re.S)
    hits=[]
    for match in pat.finditer(b):
        m=match.start('marker')
        if m+off+2>len(b):continue
        raw=read16(b,m)+read16(b,m+off)*0x4000-FLASH
        c=get_curve(b,raw)
        hits.append({'pattern':hx(match.start()),'marker':hx(m),'dpp':f'0x{read16(b,m+off):04X}','pointer':f'0x{read16(b,m):04X}','header':hx(raw) if raw>=0 else str(raw),'valid_curve':c is not None})
    valid=[h for h in hits if h['valid_curve']]
    need(not valid or all(h['header']==hx(expected.header) for h in valid),'XML and executable '+name+' addresses disagree; no output written')
    status='MATCH' if valid else 'NO_VALID_MATCH (structural pair only)'
    need(not required or bool(valid),'Required XML confirmation failed for '+name)
    return {'name':name+'_ROWAXIS','status':status,'pattern':' '.join(tokens),'dpp_offset':off,'matches':hits}


def check_map_xml(name, xml_text):
    """Validate the declared map geometry; only the supported WORD format."""
    ns={'m':'http://prj-tuning.com/mapdef'}
    root=ET.fromstring(xml_text)
    def val(path): return root.findtext('m:'+path.replace('/','/m:'),namespaces=ns)
    need(val('id')==name and val('rowAxis/id')==name+'_ROWAXIS',name+': XML map/axis reference mismatch')
    need(val('afterRowAxis')=='true',name+': expected data immediately after axis')
    need(val('conversion/width')=='2' and val('conversion/endianness')=='LoHi',name+': unsupported map format')
    factor=float(val('conversion/factor'))
    need(factor in (0.0234375, 0.023438),name+': unsupported load factor')
    return {'id':name,'after_row_axis':True,'axis_id':name+'_ROWAXIS','width':2,'endianness':'LoHi','xml_factor':factor,'xdf_factor':0.0234375}

def check_xml_definitions(b,p,definitions,required=False):
    results={}
    for name in ('LDRXN','LDRXNZK'):
        meta=check_map_xml(name,definitions[name])
        c=p.normal if name=='LDRXN' else p.knock
        result=check_axis_xml(b,p,definitions[name+'_ROWAXIS'],required,name)
        result['map_definition']=meta
        result['axis_payload']=hx(c.axis)
        result['map_payload']=hx(c.data)
        results[name]=result
    return results

def print_xml_checks(checks):
    for name,result in checks.items():
        print(f'  {name}_ROWAXIS XML: {result["status"]}')
        print(f'  {name} XML layout: afterRowAxis=true | WORD LoHi | factor {result["map_definition"]["xml_factor"]}')
        for h in result['matches']:
            print(f'  XML match {h["pattern"]} | marker {h["marker"]} | DPP {h["dpp"]} | header {h["header"]} | valid curve: {h["valid_curve"]}')


# Console presentation is separate from the plain TXT/JSON audit.
COLOR_ENABLED = None

def enable_windows_vt(stream):
    """Enable ANSI true color for the actual Windows console stream."""
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        get_mode = kernel32.GetConsoleMode
        get_mode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        get_mode.restype = wintypes.BOOL
        set_mode = kernel32.SetConsoleMode
        set_mode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        set_mode.restype = wintypes.BOOL
        handle = msvcrt.get_osfhandle(stream.fileno())
        mode = wintypes.DWORD()
        if not get_mode(handle, ctypes.byref(mode)):
            return False
        # ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING
        required = mode.value | 0x0001 | 0x0004
        return required == mode.value or bool(set_mode(handle, required))
    except (ImportError, OSError, ValueError, AttributeError):
        return False


def terminal_color(stream):
    if COLOR_ENABLED is False or os.environ.get('NO_COLOR') is not None:
        return False
    if not getattr(stream, 'isatty', lambda: False)() or os.environ.get('TERM') == 'dumb':
        return False
    if os.name == 'nt':
        return enable_windows_vt(stream)
    return True  # Offline development and testing only.


def configure_console():
    # Python 3 uses Unicode for native Windows console handles. Also make
    # redirected output UTF-8 so the box drawing characters remain intact.
    if os.name == 'nt':
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding='utf-8', errors='backslashreplace')


# Exact palette from the console mockup (24-bit ANSI true color).
PALETTE = {
    'blue': '103;232;249',     # #67E8F9
    'border': '56;184;213',    # #38B8D5
    'green': '134;239;172',    # #86EFAC
    'white': '226;232;240',    # #E2E8F0
    'muted': '148;163;184',    # #94A3B8
    'yellow': '252;211;77',    # #FCD34D
    'red': '252;165;165',      # #FCA5A5
}

def ink(value, tone, bold=False):
    return '\033['+('1;' if bold else '')+'38;2;'+PALETTE[tone]+'m'+value+'\033[0m'


def paint(line):
    plain=line.strip()
    def c(v,k,bold=False): return ink(v,k,bold)
    if not plain:return line
    if plain.startswith(('╔','╚','─')):return c(line,'border')
    if plain.startswith('║'):
        return c(line[:1],'border')+c(line[1:-1],'blue' if 'LDRXN |' in line else 'muted', 'LDRXN |' in line)+c(line[-1:],'border')
    if any(v in plain for v in ('[ERROR]','[FAIL]')):return c(line,'red',True)
    if plain.startswith('BEFORE:'):return c(line,'red')
    if any(v in plain for v in ('[ OK ]','COPY VERIFIED','UNCHANGED','PASS','Status: VERIFIED','AFTER:')):return c(line,'green',True)
    if any(v in plain for v in ('NO_VALID_MATCH','NOT VERIFIED','UNVERIFIED','[WARN]','BENCH ONLY','DO NOT FLASH','NOT CORRECTED','RECOMMENDED','IMPORTANT')):return c(line,'yellow',True)
    if plain.startswith(('1. Manual','2. Manual','Selected:','GEAR ')):return c(line,'blue',True)
    if plain.startswith('Saved:'):return c(line,'green')
    if re.match(r'^\s*(?:Bootrom Version|EPK|HWNumber|SWNumber|PartNumber|SWVersion|Engine ID|Hardware ID|Map entries|Aliases|Definitions|Checksums found:|Errors corrected:)\s+',line):
        match=re.match(r'^(.*?\S)(\s{2,})(\S.*)$',line)
        if match:return c(match[1],'blue')+match[2]+c(match[3],'white',True)
    if plain.isupper() and len(plain)<85 and not plain.startswith('0X'):return c(line,'blue',True)
    # Keep addresses bright blue and ordinary text light, like the mockup.
    parts=re.split(r'(\b0x[0-9A-Fa-f]+\b)',line)
    return ''.join(c(v,'blue' if i%2 else 'white') for i,v in enumerate(parts) if v)


def print(*args,sep=' ',end='\n',file=None,flush=False):
    stream=sys.stdout if file is None else file
    if not terminal_color(stream):
        return builtins.print(*args,sep=sep,end=end,file=stream,flush=flush)
    text=sep.join(str(a) for a in args)
    return builtins.print('\n'.join(paint(l) for l in text.split('\n')),end=end,file=stream,flush=flush)


def prompt(label):
    return input(ink(label,'blue',True) if terminal_color(sys.stdout) else label)


def me7check_fields(output):
    fields={}
    for name,label in [('Bootrom Version','Bootrom Version'),('EPK','EPK')]:
        m=re.search(r'^\s*(?:->\s*)?'+re.escape(name)+r'\s*=\s*(.+?)\s*$',output,re.M|re.I)
        if m:fields[label]=m[1].strip()
    names={'SSECUHN':'HWNumber','SSECUSN':'SWNumber','VAG part number':'PartNumber','VAG sw number':'SWVersion','engine id':'Engine ID'}
    for match in re.finditer(r"^\s*-\s*'([^']+)'\s*(?:\(([^)]+)\))?\s*$",output,re.M):
        value=match[1].strip();key=names.get((match[2] or '').strip())
        if key:fields[key]=value
        elif value.startswith('HW_'):fields['Hardware ID']=value
    return fields


def show_ecu_fields(fields):
    for name in ('Bootrom Version','EPK','HWNumber','SWNumber','PartNumber','SWVersion','Engine ID','Hardware ID'):
        print(f'  {name:<18} {fields.get(name,"Not reported")}')


def title(label):
    print('\n'+'─'*72+'\n '+label+'\n'+'─'*72)

def describe_curve(name,c):
    print(f'  {name:<20} {hx(c.data)}  {c.count*2:>3} B | {c.count} x 1 WORD')
    print(f'  {name+" AXIS":<20} {hx(c.axis)}  {c.count*2:>3} B | RPM (X * 0.25)')
    print(f'  {"Header / length":<20} {hx(c.header)}    2 B | {c.count} points')


def detailed_report(original,out,p,targets,cave,code,writes):
    title('GEAR MAPS — COPIED FROM OEM LDRXN')
    for i,c in enumerate(targets,1):
        print(f'\n  GEAR {i}  |  {c.size} B  |  COPY VERIFIED')
        print(f'  Source block    {hx(p.normal.header)} - {hx(p.normal.header+p.normal.size-1)}')
        print(f'  Target block    {hx(c.header)} - {hx(c.header+c.size-1)}')
        describe_curve(f'LDRXN_GEAR{i}',c)
        op,page=ptr(c.header)
        print(f'  CPU address     {hx(FLASH+c.header)} | DPP 0x{page:04X} | offset 0x{op:04X}')
    title('ASM INJECTION / ORIGINAL CALLS')
    print(f'  OEM interpolation  BIN {hx(p.lookup)} | CPU {hx(FLASH+p.lookup)}')
    print(f'  BBG wrapper        BIN {hx(cave)} - {hx(cave+len(code)-1)} | {len(code)} B')
    print(f'  Wrapper CPU        {hx(FLASH+cave)}')
    print(f'  BBG signature      {hx(cave+len(code))} - {hx(cave+len(code)+len(MARK)-1)} | {len(MARK)} B')
    for name,h in zip(('LDRXNZK','LDRXN'),p.hooks):
        print(f'\n  {name} lookup hook   BIN {hx(h)} | CPU {hx(FLASH+h)}')
        print(f'  BEFORE: {original[h:h+4].hex(" ").upper()}  (CALLS OEM)')
        print(f'  AFTER:  {out[h:h+4].hex(" ").upper()}  (CALLS BBG wrapper)')
        print(f'  RETURN: {hx(FLASH+h+4)} | original CALLS executed within wrapper')
    title('FLASH WRITE AUDIT')
    print(f'  {"Region":<24} {"Start":>10} {"End incl.":>10} {"Bytes":>7} {"Changed":>8}')
    for at,k,label in sorted(writes):
        changed=sum(a!=b for a,b in zip(original[at:at+k],out[at:at+k]))
        print(f'  {label:<24} {hx(at):>10} {hx(at+k-1):>10} {k:>7} {changed:>8}')
    print(f'\n  Total write ranges: {len(writes)} | reserved/written bytes: {sum(k for _,k,_ in writes)}')
    print(f'  Actual changed bytes: {sum(a!=b for a,b in zip(original,out))}')
    print('  OEM LDRXN / LDRXNZK blocks: UNCHANGED (byte comparison)')
    print('  No new RAM / bank indicator / CAN hook.')
    print('  Unknown gear: OEM LDRXN / LDRXNZK (no extra interpolation)')
    print('  Addresses above: BIN file offsets unless explicitly marked CPU or RAM.')
    title('VALIDATION STATUS')
    print('  Structural preflight: PASS (not a hardware test)')
    print('  Checksum: NOT CORRECTED AT PATCH STAGE')
    print('  MUL/DIV context: SCXT MDC, MDH, MDL; restore MDL, MDH, MDC')
    print('  ASM ABI, FLASH cave ownership, timing and hardware: UNVERIFIED')
    print('  BENCH ONLY — DO NOT FLASH AS-IS.')

def hole(b,size,starts,window,guard=16):
    """FF run heuristic from MM; guard both ends and forbid crossing page/segment."""
    needle=b'\xff'*(size+2*guard)
    for start in starts:
        at=start
        while True:
            h=b.find(needle,at)
            if h<0: break
            x=(h+guard+15)&~15
            if x+size+guard>len(b): break
            if x//window!=(x+size-1)//window:
                at=((x//window)+1)*window; continue
            if b[x-guard:x+size+guard]==b'\xff'*(size+2*guard): return x
            at=h+16
    raise BBGError(f'No guarded FF hole for {size} bytes')


class Asm:
    """Minimal C167 encoder; labels use absolute JMPS for long jumps."""
    def __init__(self): self.b=bytearray();self.labels={};self.fix=[]
    def emit(self,*v):
        for x in v: self.b.extend(bytes([x]) if isinstance(x,int) else x)
    def label(self,n):
        need(n not in self.labels,'Duplicate label '+n); self.labels[n]=len(self.b)
    def jmp(self,n): self.fix.append((len(self.b),n,'far'));self.emit(0xFA,0,0,0)
    def jr(self,cc,n): self.fix.append((len(self.b),n,'rel'));self.emit((cc<<4)|0xD,0)
    def push(self,r): self.emit(0xEC,r)
    def pop(self,r): self.emit(0xFC,r)
    def imm(self,r,n): self.emit(0xE6,0xF0+r,u16(n))
    def mov(self,d,s): self.emit(0xF0,(d<<4)|s)
    def cmp(self,r,n): self.emit(0x46,0xF0+r,u16(n))
    def extp(self,page): self.emit(0xD7,0x40,u16(page))
    def stack_load(self,r,offset):
        # SP is FE12; use EXTS #0,#1 for physical internal stack address.
        self.emit(0xF2,0xFB,0x12,0xFE,0xD7,0,0,0,0xD4,(r<<4)|11,u16(offset))
    def stack_store(self,r,offset):
        self.emit(0xF2,0xFB,0x12,0xFE,0xD7,0,0,0,0xC4,(r<<4)|11,u16(offset))
    def finish(self,base):
        for at,n,kind in self.fix:
            dest=self.labels[n]
            if kind=='far': self.b[at:at+4]=far(0xFA,base+dest)
            else:
                d=dest-at-2
                need(d%2==0 and -256<=d<=254,'Relative branch out of range: '+n)
                self.b[at+1]=(d//2)&255
        return bytes(self.b)


def wrapper(p,e,targets,base):
    """Call the original branch, then cap R4 via the same Bosch lookup.
    Stack contains original RPM sample, OEM PSW, OEM GPRs + MD state, running cap.
    No persistent RAM. Unknown gear returns the untouched OEM result (LDRXN or LDRXNZK).
    """
    a=Asm(); regs=[0xF0+i for i in range(16) if i!=4]; md=[0x87,0x06,0x07] # MDC, MDH, MDL; MDL read clears MDRIU
    # Original MOV R14,mem immediately precedes the hook; PUSH samples same word.
    a.push(0xFE); a.emit(p.call); a.push(0x88)
    for r in regs: a.push(r)
    # C167CR user manual, System Programming 21-2: save MDC before reading
    # MDL and initialize internal MUL/DIV state, retaining MDRIU (bit 4).
    # SCXT MDC,#0010h pushes the original MDC before writing the new value.
    a.emit(0xC6,0x87,u16(0x0010))
    a.push(0x06); a.push(0x07) # MDH, MDL (reading MDL clears MDRIU)
    a.push(0xF4)
    psw_off=2*(1+len(regs)+len(md)); rpm_off=psw_off+2
    a.extp(e.gear>>14); a.emit(0xC2,0xF4,u16(e.gear&0x3FFF)) # MOVBZ R4,mem (byte, including odd address)
    for i in range(len(targets)):
        a.cmp(4,i+1); a.jr(3,f'next_{i}'); a.jmp(f'gear_{i}'); a.label(f'next_{i}')
    a.jmp('done')
    def clamp(target,label):
        o,pg=ptr(target.header)
        a.imm(12,o); a.imm(13,pg); a.stack_load(14,rpm_off)
        a.emit(p.call); a.pop(0xF5) # previous cap
        a.emit(0x40,0x45); a.jr(0xF,label) # unsigned R4 <= R5
        a.mov(4,5); a.label(label); a.push(0xF4)
    for i,c in enumerate(targets):
        a.label(f'gear_{i}');clamp(c,f'keep_{i}'); a.jmp('done')
    a.label('done')
    # Replace saved input-RPM slot with duplicate OEM PSW so the final two POP PSW
    # remove both slots without clobbering any restored working register.
    a.stack_load(10,psw_off); a.stack_store(10,rpm_off)
    a.pop(0xF4)
    # MDL/MDH writes set MDRIU, so restore the saved MDC LAST.
    for r in reversed(regs+md): a.pop(r)
    a.pop(0x88);a.pop(0x88);a.emit(0xDB,0)
    return a.finish(base)


def prepare(original,p,e,n):
    b=bytearray(original); targets=[]; writes=[]
    def write(at,blob,label):
        need(b[at:at+len(blob)]==b'\xff'*len(blob),f'{label}: non-FF destination')
        b[at:at+len(blob)]=blob;writes.append((at,len(blob),label))
    src=original[p.normal.header:p.normal.header+p.normal.size]
    for i in range(n):
        at=hole(b,len(src),(0xC0000,0x70000),0x4000)
        c=Curve(at,p.normal.count);write(at,src,f'LDRXN_GEAR{i+1}');targets.append(c)
    dummy=wrapper(p,e,targets,0xB0000)
    size=len(dummy)+len(MARK)
    cave=hole(b,size,(0xB0000,0x70000),0x10000)
    code=wrapper(p,e,targets,cave)
    write(cave,code+MARK,'BBG wrapper')
    for h in p.hooks:
        need(bytes(b[h:h+4])==p.call,'Original CALLS changed')
        b[h:h+4]=far(0xDA,cave);writes.append((h,4,'LDR lookup hook'))
    for c in (p.normal,p.knock):
        need(b[c.header:c.header+c.size]==original[c.header:c.header+c.size],'OEM curve modified')
    for c in targets: need(b[c.header:c.header+c.size]==src,'Copy verification failed')
    allowed=bytearray(SIZE)
    for at,k,label in writes: allowed[at:at+k]=b'\1'*k
    need(all(a==z or allowed[i] for i,(a,z) in enumerate(zip(original,b))),'Unexpected BIN difference')
    return bytes(b),targets,cave,code,writes


def xdf_tree(p,targets):
    root=ET.Element('XDFFORMAT',version='1.80'); header=ET.SubElement(root,'XDFHEADER')
    def tag(el,k,v): ET.SubElement(el,k).text=str(v)
    for k,v in [('flags','0x1'),('fileversion',VERSION),('deftitle','LDRXN Boost by Gear — MANUAL — BENCH'),('description','OEM LDRXN/LDRXNZK + independent gear limits; do not flash unvalidated.'),('author','LDRXN')]:tag(header,k,v)
    ET.SubElement(header,'BASEOFFSET',offset='0',subtract='0')
    ET.SubElement(header,'DEFAULTS',datasizeinbits='8',sigdigits='2',outputtype='1',signed='0',lsbfirst='0',float='0')
    ET.SubElement(header,'REGION',type='0xFFFFFFFF',startaddress='0x0',size='0x100000',regioncolor='0x0',regionflags='0x0',name='Binary File',desc='1 MiB FLASH')
    ET.SubElement(header,'CATEGORY',index='0x0',name='OEM reference')
    ET.SubElement(header,'CATEGORY',index='0x1',name='Boost by Gear')
    # Actual V4 LDRXN template shape, embedded below during creation.
    for i,(name,c) in enumerate([('LDRXN',p.normal),('LDRXNZK',p.knock)]+[(f'LDRXN_GEAR{i+1}',c) for i,c in enumerate(targets)]):
        el=ET.fromstring(XDF_LDR_TEMPLATE);el.set('uniqueid',hex(0x6000+i))
        el.find('title').text=name
        el.find('description').text=('OEM calibration (preserved by patch)' if i<2 else f'Gear {i-1}: additional max load cap; independent RPM axis; cannot raise OEM raw limit.')
        for old in el.findall('CATEGORYMEM'):el.remove(old)
        el.insert(2,ET.Element('CATEGORYMEM',index='0',category='1' if i<2 else '2'))
        axes={a.get('id'):a for a in el.findall('XDFAXIS')}
        x=axes['x'];z=axes['z']; xd=x.find('EMBEDDEDDATA');zd=z.find('EMBEDDEDDATA')
        xd.attrib.update(mmedaddress=hex(c.axis),mmedelementsizebits='16',mmedtypeflags='0x02',mmedcolcount=str(c.count),mmedmajorstridebits='16',mmedminorstridebits='0')
        x.find('indexcount').text=str(c.count);x.find('units').text='RPM';x.find('MATH').set('equation','0.25 * X')
        zd.attrib.update(mmedaddress=hex(c.data),mmedelementsizebits='16',mmedtypeflags='0x02',mmedrowcount='1',mmedcolcount=str(c.count),mmedmajorstridebits='0',mmedminorstridebits='0')
        z.find('units').text='%';z.find('MATH').set('equation','0.0234375 * X')
        for k,v in [('decimalpl','4'),('min','0'),('max','1535.9765625')]:
            t=z.find(k)
            if t is None:t=ET.SubElement(z,k)
            t.text=v
        root.append(el)
    ET.indent(root,space='  ');return ET.ElementTree(root)


GEAR_RECOGNITION_NOTICE = """Gear recognition check is RECOMMENDED before using Boost by Gear.
Your original gear recognition may already work correctly. If every gear is
recognized correctly, no NVQUOT calibration changes are necessary.

Use ME7Logger to log each physical gear (1 through the selected gear count)
with the clutch fully engaged, at steady speed and light load in safe test
conditions. Full throttle is not required. Record the actual gear separately
and compare it with gangi (SelectedGear).

Recommended log variables (if available in your .ecu definition):
  gangi       Recognized gear
  nvquot_w    Engine speed / vehicle speed ratio
  nmot_w      Engine speed
  vfil_w      Filtered vehicle speed (or vfzg_w if available)
  B_kuppl     Clutch pedal status

If a gear is incorrectly recognized, verify the OEM BBGANG gear recognition
and the corresponding NVQUOT lower/upper thresholds (NVQUOT1U/1O through
NVQUOT5U/5O or NVQUOT6U/6O, as applicable). If nvquot_w is unavailable,
RPM / vehicle speed can assist diagnosis, but is not a verified raw NVQUOT
calibration value. Verify scaling, units and addresses independently.

NVQUOT locator patterns are NOT included in this tool. Users must locate
these calibration parameters themselves in a matching XDF/DAMOS/A2L/KP or
by disassembling their own BIN, and correct them manually if necessary.
The patcher does NOT locate, edit or generate NVQUOT definitions in XDF.
Incorrect gangi can select the wrong gear load limit.

Status: NOT VERIFIED BY PATCHER. A successful structural preflight does not
confirm correct gear recognition. This notice does not authorize flashing
an unvalidated BENCH binary."""


def gear_recognition_notice(n):
    return ("\n" + "─"*72 + "\n GEAR RECOGNITION CHECK — ME7LOGGER / NVQUOT\n"
            + "─"*72 + f"\n Selected gearbox: Manual {n} gears\n\n"
            + GEAR_RECOGNITION_NOTICE + "\n")


class ME7Tools:
    """Run local user-supplied executables; never use a shell or stale ECU output."""
    def __init__(self, root, tools_dir=None):
        need(os.name == 'nt', 'This edition runs the EXE tools on Windows only.')
        self.root=Path(root).resolve()
        self.tools_dir=Path(tools_dir or root).resolve()
        self.history=[]
    def executable(self,name):
        p=self.tools_dir/name
        need(p.is_file(),f'Missing required tool: {p}')
        return p
    def path_arg(self,p):
        return str(Path(p).resolve())
    def run(self,name,*paths):
        exe=self.executable(name)
        args=[str(exe)] + [str(x) if isinstance(x,str) else self.path_arg(x) for x in paths]
        try:
            r=subprocess.run(args,cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,shell=False)
        except subprocess.TimeoutExpired as ex:
            raise BBGError(f'{name}: timed out') from ex
        output=r.stdout.decode('utf-8',errors='replace')
        self.history.append({'tool':name,'args':args,'returncode':r.returncode,'output':output})
        if r.returncode!=0:
            print('  [ERROR] '+name+f' (exit {r.returncode})')
            print(output.rstrip())
        need(r.returncode==0,f'{name} failed (exit {r.returncode})')
        return output
    def check(self,p,label):
        title(label)
        output=self.run('ME7Check.exe',Path(p))
        fields=me7check_fields(output)
        show_ecu_fields(fields)
        # Do not infer checksum validity merely from exit code zero.
        if not re.search(r'^\s*(?:->\s*)?No errors found\b',output,re.I|re.M):
            print('  [ERROR] ME7Check did not confirm checksum validity')
            print(output.rstrip())
        need(re.search(r'^\s*(?:->\s*)?No errors found\b',output,re.I|re.M) is not None,
             'ME7Check did not explicitly report No errors found; refusing to continue.')
        need(not re.search(r'^\s*(?:->\s*)?(?:ERROR\b|[1-9]\d* errors? found\b)',output,re.I|re.M),
             'ME7Check reported errors; refusing to continue.')
        print('  [ OK ] ME7Check: No errors found. File is OK.')
        return fields
    def generate_ecu(self,p,original):
        title('ME7INFO — GENERATE ECU DEFINITION')
        sub=self.root/'ecus';sub.mkdir(exist_ok=True)
        target=sub/(p.stem+'.ecu');dest=self.root/target.name
        # Explicit output path follows the documented -o syntax. Preserve old files.
        def backup(path):
            if not path.exists():return None
            for i in range(1,10000):
                b=path.with_name(path.name+f'.bak{i}')
                if not b.exists():
                    path.rename(b);print('  Previous definition backed up:',b);return b
            raise BBGError('Too many ECU definition backups')
        old=backup(target)
        try:
            output=self.run('ME7Info.exe','-o',target,p)
            for pat,label in [(r'read (\d+) map entries','Map entries'),(r'mapped (\d+) aliases','Aliases'),(r'written (\d+) definitions','Definitions')]:
                match=re.search(pat,output,re.I)
                if match:print(f'  {label:<18} {match[1]}')
            need(target.is_file() and target.stat().st_size>0,'ME7Info did not create the expected new .ecu file')
            parse_ecu(target,original)
            if dest.is_file() and dest.read_bytes()==target.read_bytes():
                target.unlink()
            else:
                saved=backup(dest)
                try: shutil.move(str(target),str(dest))
                except Exception:
                    if saved and not dest.exists():saved.rename(dest)
                    raise
            print('  [ OK ] ECU definition:',dest.name)
            print('  Source folder: ecus/ → application directory')
            return dest
        except Exception:
            if target.is_file():target.unlink()
            if old and not target.exists():old.rename(target)
            raise
    def correct(self,raw,corrected,expected,protected):
        title('ME7SUM — AUTOMATIC CHECKSUM CORRECTION')
        output=self.run('me7sum.exe',raw,corrected)
        found=re.search(r'Found (\d+) checksums',output,re.I)
        fixed=re.search(r'(\d+)/(\d+) error\(s\).*?corrected',output,re.I)
        if found:print('  Checksums found:  '+found[1])
        if fixed:print('  Errors corrected: '+fixed[1]+'/'+fixed[2])
        need(corrected.is_file(),'me7sum did not generate an output file')
        b=corrected.read_bytes()
        need(len(b)==SIZE,'me7sum produced an invalid BIN size')
        need(raw.read_bytes()==expected,'me7sum modified the input candidate unexpectedly')
        for start,count,label in protected:
            need(b[start:start+count]==expected[start:start+count],f'me7sum changed protected range: {label}')
        self.check(corrected,'FINAL ME7CHECK — CORRECTED BIN')
        need(corrected.read_bytes()==b,'Corrected BIN changed during final check')
        print('  [ OK ] Checksum corrected and independently checked (BENCH only)')
        return b


def changed_ranges(before,after):
    result=[];start=None
    for i,(a,b) in enumerate(zip(before,after)):
        if a!=b:
            if start is None:start=i
        elif start is not None:
            result.append((start,i-start));start=None
    if start is not None:result.append((start,len(before)-start))
    return result


# Manual addresses refer to map payload by default. Explicit prefixes can
# designate the RPM axis or the 16-bit point-count header instead.
ADDRESS_HELP = (
    'Enter an address from the ORIGINAL matching BIN / XDF / DAMOS.\n'
    '  Default: map DATA address (first load WORD), not the RPM axis.\n'
    '  HEX: 0x01EAD2 | 01EAD2 | 1ead2h | $1EAD2\n'
    '  DEC: dec:125650 | 0d125650 (decimal requires an explicit prefix)\n'
    '  CPU FLASH: 0x81EAD2 (base 0x800000 is removed automatically)\n'
    '  Optional: axis:0x01EAB2 | header:0x01EAB0\n'
    '  Bare digits are HEX, not decimal. Type Q to cancel.\n'
    '  Examples only; use the actual addresses for your own ECU.'
)


def parse_map_address(text):
    """Normalize a user address to the 16-WORD map data offset in the BIN."""
    s=text.strip().lower()
    kind='data'
    for prefix in ('data:', 'axis:', 'header:'):
        if s.startswith(prefix):
            kind=prefix[:-1]; s=s[len(prefix):].strip(); break
    if re.fullmatch(r'(?:dec:|0d)[0-9]+',s):
        value=int(s[4:] if s.startswith('dec:') else s[2:],10)
    else:
        if s.startswith('0x'): s=s[2:]
        elif s.startswith('$'): s=s[1:]
        elif s.endswith('h'): s=s[:-1]
        need(re.fullmatch(r'[0-9a-f]{1,8}',s) is not None,'Invalid address format; enter HEX or explicit dec: / 0d')
        value=int(s,16)
    if FLASH<=value<FLASH+SIZE: value-=FLASH
    need(0<=value<SIZE and value%2==0,'Address must be an aligned WORD in this 1 MiB BIN or CPU FLASH')
    data=value+{'data':0,'axis':32,'header':34}[kind]
    need(34<=data<=SIZE-32,'Map data/axis/header would exceed BIN boundaries')
    return data


def validate_manual(b,name,text):
    data=parse_map_address(text)
    curve=get_curve(b,data-34)
    need(curve is not None and curve.data==data,
         f'{name}: {hx(data)} is not a supported 16-point WORD map with preceding RPM axis and header')
    return data


def resolve_maps(b,e,normal_text=None,knock_text=None,interactive=None):
    """Auto first; on failure allow explicit map addresses, never guessed hooks."""
    if interactive is None: interactive=sys.stdin.isatty()
    normal=validate_manual(b,'LDRXN',normal_text) if normal_text is not None else None
    knock=validate_manual(b,'LDRXNZK',knock_text) if knock_text is not None else None
    try:
        pair=locate(b,e,normal,knock)
        mode='MANUAL_CLI' if normal is not None or knock is not None else 'AUTO'
    except BBGError as ex:
        print(f'  [WARN] Map auto-detection/selection failed: {ex}')
        if not interactive or (normal is not None and knock is not None):
            raise BBGError('No verified map/hook pair. Supply --addr-ldrxn and --addr-ldrxnzk with original map addresses; unsupported ASM layouts require disassembly. No patched BIN written.') from ex
        title('MANUAL MAP ADDRESS ENTRY')
        print(ADDRESS_HELP)
        print('  [WARN] Manual entry does NOT bypass ASM / XML / geometry validation.')
        while True:
            entered=[]
            for name,existing in (('LDRXN',normal),('LDRXNZK',knock)):
                if existing is not None:
                    print(f'  {name}: {hx(existing)} (CLI supplied)'); entered.append(existing); continue
                while True:
                    try: text=prompt(f'  Enter {name} address [Q = cancel]: ').strip()
                    except EOFError: raise BBGError('Manual entry cancelled: end of input') from None
                    need(text.lower()!='q','Manual entry cancelled; no patched BIN written')
                    try: value=validate_manual(b,name,text)
                    except BBGError as bad: print(f'  [ERROR] {bad}'); continue
                    print(f'  [ OK ] {name} geometry: {hx(value)}'); entered.append(value); break
            try: pair=locate(b,e,*entered)
            except BBGError as bad:
                print(f'  [ERROR] {bad}')
                print('  [WARN] Addresses alone cannot identify unsupported or ambiguous ASM hooks.')
                try: retry=prompt('  Retry manual entry? [y/N]: ').strip().lower()
                except EOFError: retry=''
                need(retry=='y','No verified map/hook pair; no patched BIN written')
                continue
            normal,knock=entered; mode='MANUAL_INTERACTIVE'; break
    return pair,{'mode':mode,'manual_ldrxn':hx(normal) if normal is not None else None,
                 'manual_ldrxnzk':hx(knock) if knock is not None else None,
                 'executable_pair':pair.layout,'hook_validation':'STRUCTURAL_ONLY'}


def main():
    configure_console()
    ap=argparse.ArgumentParser(description='LDRXN Boost by Gear | ME7.5 1MB | MANUAL | BENCH ONLY')
    ap.add_argument('bin',type=Path);ap.add_argument('--ecu',type=Path);ap.add_argument('--gears',type=int,choices=(5,6))
    ap.add_argument('--addr-ldrxn',help='LDRXN address: HEX (bare/0x/h/$), dec:N, CPU FLASH or axis:/header:; never bypasses hook validation')
    ap.add_argument('--addr-ldrxnzk',help='LDRXNZK address: same formats as --addr-ldrxn')
    ap.add_argument('--axis-xml',type=Path,help='Optional external LDRXN_ROWAXIS XML; built-in supplied pattern used by default')
    ap.add_argument('--xml-dir',type=Path,help='Optional directory containing all four Audi XML definitions')
    ap.add_argument('--require-axis-xml',action='store_true',help='Require matching XML locators for BOTH maps in addition to structural pair')
    ap.add_argument('--output-dir',type=Path);ap.add_argument('--dry-run',action='store_true',help='Analyze only; no patched BIN or checksum output (ECU generation still runs)');ap.add_argument('--bench-write',action='store_true',help='Create BENCH files (default in automatic mode)')
    ap.add_argument('--offline',action='store_true',help='Developer diagnostics only: use existing .ecu; skip all EXE tools; --bench-write required for output')
    ap.add_argument('--tools-dir',type=Path,help='Directory containing all three EXEs; defaults to application directory')
    ap.add_argument('--no-color',action='store_true',help='Disable ANSI console colors')
    args=ap.parse_args()
    global COLOR_ENABLED
    COLOR_ENABLED=False if args.no_color else None
    p=args.bin.resolve();original=p.read_bytes()
    need(len(original)==SIZE,'Only 1 MiB BIN is supported');need(all(mark not in original for mark in (MARK,V06_MARK,V03_MARK,V02_MARK,OLD_MARK)),'BBG already present')
    print('\n╔'+'═'*70+'╗')
    print('║'+'LDRXN | BOOST BY GEAR'.center(70)+'║')
    print('║'+f'ME7.5 1MB • MANUAL ONLY • {VERSION.upper()}'.center(70)+'║')
    print('╚'+'═'*70+'╝')
    root=Path(__file__).resolve().parent
    tools=None
    if args.offline:
        ecu=(args.ecu or p.with_suffix('.ecu')).resolve()
        need(ecu.is_file(),'Offline mode requires matching .ecu')
        print('  [WARN] OFFLINE: external checks and checksum correction disabled.')
    else:
        need(args.ecu is None,'Automatic mode always generates a new .ecu; use --offline --ecu for diagnostics.')
        tools=ME7Tools(root,args.tools_dir)
        for name in ('ME7Check.exe','ME7Info.exe','me7sum.exe'):tools.executable(name)
        check_fields=tools.check(p,'ME7CHECK — ORIGINAL BIN / ECU IDENTIFICATION')
        ecu=tools.generate_ecu(p,original)
        need(p.read_bytes()==original,'Original BIN changed during tool execution')
    e=parse_ecu(ecu,original)
    if tools is None:
        title('ECU IDENTIFICATION')
        for k,v in e.identity.items():print(f'  {k:<18} {v}')
    else:
        for k,v in e.identity.items():
            if k in check_fields:need(check_fields[k]==v,f'ME7Check/ME7Info identity mismatch: {k}')
        print('  [ OK ] ECU definition identity checked against BIN')
    title('RAM VARIABLES')
    print(f'  gangi            {hx(e.gear)} (BYTE) | Selected gear')
    print(f'  nmot_w           {hx(e.rpm)} (WORD) | Engine speed')
    title('MAP DETECTION — AUTO / MANUAL')
    pair,detection=resolve_maps(original,e,args.addr_ldrxn,args.addr_ldrxnzk)
    print(f'  [ OK ] Map selection: {detection["mode"]} | executable pair {pair.layout}')
    definitions=MAP_XML.copy()
    if args.xml_dir:
        for name in definitions: definitions[name]=(args.xml_dir/(name+'.audi.xml')).read_text(encoding='utf-8')
    if args.axis_xml: definitions['LDRXN_ROWAXIS']=args.axis_xml.read_text(encoding='utf-8')
    xml_check=check_xml_definitions(original,pair,definitions,args.require_axis_xml)
    title('DETECTED MAPS — OEM / FLASH OFFSETS')
    describe_curve('LDRXN',pair.normal)
    print()
    describe_curve('LDRXNZK',pair.knock)
    title('XML CROSS-CHECK — BOTH OEM MAPS')
    print_xml_checks(xml_check)
    print(f'  Executable pair: {pair.layout} | helper {hx(pair.lookup)}')
    n=args.gears
    title('TRANSMISSION CONFIGURATION')
    if n is None:
        need(sys.stdin.isatty(),'Use --gears 5 or --gears 6 in noninteractive mode')
        print('  1. Manual 5 gears\n  2. Manual 6 gears')
        choice=prompt('Select [1/2]: ').strip();need(choice in ('1','2'),'Invalid choice');n=int(choice)+4
    print(f'  Selected: Manual {n} gears')
    print('  Unknown gear: return original OEM map result')
    out,targets,cave,code,writes=prepare(original,pair,e,n)
    import contextlib
    buffer=io.StringIO()
    with contextlib.redirect_stdout(buffer):
        title('ECU IDENTIFICATION')
        for k,v in e.identity.items():print(f'  {k:<16} {v}')
        title('RAM VARIABLES')
        print(f'  gangi {hx(e.gear)} BYTE | nmot_w {hx(e.rpm)} WORD')
        title('MAP DETECTION — AUTO / MANUAL')
        print(f'  Mode: {detection["mode"]}')
        for k in ('manual_ldrxn','manual_ldrxnzk'):print(f'  {k}: {detection[k]}')
        title('DETECTED OEM MAPS')
        describe_curve('LDRXN',pair.normal);describe_curve('LDRXNZK',pair.knock)
        print_xml_checks(xml_check)
        print(f'  {pair.layout} | Manual {n} gears')
        print(f'  Input SHA256:  {sha(original)}\n  Output SHA256: {sha(out)}')
    summary=buffer.getvalue(); buffer=io.StringIO()
    with contextlib.redirect_stdout(buffer):detailed_report(original,out,pair,targets,cave,code,writes)
    details=buffer.getvalue();print(details,end='')
    txt_report=summary+details
    if args.dry_run or (args.offline and not args.bench_write):
        print('PRE-FLIGHT ONLY — no patched BIN written.')
        print(gear_recognition_notice(n),end='');return 0
    d=(args.output_dir or p.parent).resolve();d.mkdir(parents=True,exist_ok=True)
    stem=f'{p.stem}_BBG_{n}G_BENCH'; paths=[d/(stem+s) for s in ('.bin','.xdf','.csv','.json','.txt')]
    cs_path=d/(stem+'_CSOK.bin')
    if tools:paths.append(cs_path)
    need(all(not x.exists() for x in paths),'Output exists; choose a different --output-dir')
    report={'version':VERSION,'status':'UNVALIDATED_BENCH_CHECKSUM_REQUIRED','identity':e.identity,'input_sha256':sha(original),'output_sha256':sha(out),'gear_ram':hx(e.gear),'rpm_ram':hx(e.rpm),'lookup':hx(pair.lookup),'lookup_preview':original[pair.lookup:pair.lookup+128].hex(' '),'hooks':[{'offset':hx(h),'old':pair.call.hex(),'new':far(0xDA,cave).hex()} for h in pair.hooks],'wrapper':hx(cave),'wrapper_hex':code.hex(' '),'gear_count':n,'axis_xml':xml_check,'unknown_gear':'original OEM branch result (LDRXN or LDRXNZK), no gear lookup','maps':[{'name':name,'header':hx(c.header),'axis':hx(c.axis),'data':hx(c.data),'count':c.count} for name,c in [('LDRXN',pair.normal),('LDRXNZK',pair.knock)]+[(f'LDRXN_GEAR{i+1}',c) for i,c in enumerate(targets)]],'writes':[{'offset':hx(a),'end_inclusive':hx(a+s-1),'cpu':hx(FLASH+a),'size':s,'changed_bytes':sum(x!=y for x,y in zip(original[a:a+s],out[a:a+s])),'name':k,'before_hex':original[a:a+s].hex(' '),'after_hex':out[a:a+s].hex(' ')} for a,s,k in writes]}
    report['map_detection']=detection
    report['muldiv_context']={'save':['SCXT MDC,#0010h','PUSH MDH','PUSH MDL'],'restore':['POP MDL','POP MDH','POP MDC'],'validation':'MODEL_ONLY','extra_stack_words':21}
    report['gear_recognition_check']={'status':'NOT_VERIFIED','recommended':True,'nvquot_locator_included':False,'nvquot_modified':False,'notice':GEAR_RECOGNITION_NOTICE}
    tree=xdf_tree(pair,targets)
    corrected=None;cs_ranges=[]
    if tools:
        # Stage in a fresh directory; never publish an unverified CSOK file.
        with tempfile.TemporaryDirectory(prefix='bbg_checksum_',dir=d) as td:
            raw=Path(td)/'candidate.bin';fixed=Path(td)/'corrected.bin';raw.write_bytes(out)
            protected=writes+[(c.header,c.size,name) for c,name in [(pair.normal,'OEM LDRXN'),(pair.knock,'OEM LDRXNZK')]]
            corrected=tools.correct(raw,fixed,out,protected)
        need(p.read_bytes()==original,'Original BIN changed during tool execution')
        cs_ranges=changed_ranges(out,corrected)
        report.update(status='UNVALIDATED_BENCH_CHECKSUM_VERIFIED',corrected_sha256=sha(corrected),corrected_file=cs_path.name,
                      checksum_changes=[{'offset':hx(a),'size':k,'before_hex':out[a:a+k].hex(' '),'after_hex':corrected[a:a+k].hex(' ')} for a,k in cs_ranges])
        msg=f'\nCHECKSUM CORRECTION / FINAL ME7CHECK\n  Status: VERIFIED (not hardware validated)\n  Corrected SHA256: {sha(corrected)}\n  Changed bytes: {sum(k for a,k in cs_ranges)}\n'
        msg+=''.join(f'  {hx(a)} - {hx(a+k-1)} | {k} B\n' for a,k in cs_ranges)
        print(msg,end='');txt_report+=msg
        txt_report+='\nEXTERNAL TOOL OUTPUT\n'+'\n'.join(x['tool']+'\n'+x['output'] for x in tools.history)
    report['external_tools']=tools.history if tools else []
    report['ecu_definition']=str(ecu)
    created=[]
    try:
        with paths[0].open('xb') as f:created.append(paths[0]);f.write(out)
        with paths[1].open('xb') as f:created.append(paths[1]);tree.write(f,encoding='utf-8',xml_declaration=True)
        with paths[2].open('x',encoding='utf-8-sig',newline='') as f:
            created.append(paths[2]);w=csv.writer(f);w.writerow(['name','header','axis','data','count']);w.writerows([[m[k] for k in ('name','header','axis','data','count')] for m in report['maps']]);w.writerow([]);w.writerow(['write','offset','size']);w.writerows([[k,hx(a),s] for a,s,k in writes]);w.writerow([]);w.writerow(['checksum offset','size']);w.writerows([[hx(a),k] for a,k in cs_ranges])
        if corrected is not None:
            with cs_path.open('xb') as f:created.append(cs_path);f.write(corrected)
        with paths[3].open('x',encoding='utf-8') as f:created.append(paths[3]);json.dump(report,f,indent=2)
        with paths[4].open('x',encoding='utf-8') as f:created.append(paths[4]);f.write(txt_report+'\nOUTPUT FILES\n'+'\n'.join(str(x) for x in paths)+'\n'+gear_recognition_notice(n))
    except Exception:
        for x in created:x.unlink(missing_ok=True)
        raise
    for x in paths:print('Saved:',x)
    print('BENCH ONLY — '+('CHECKSUM VERIFIED; HARDWARE UNVERIFIED.' if corrected is not None else 'CHECKSUM NOT CORRECTED.')+' DO NOT FLASH AS-IS.')
    print(gear_recognition_notice(n),end='');return 0

# Template extracted from the supplied V4 MultiMap builder.
XDF_LDR_TEMPLATE = '<XDFTABLE uniqueid="0x252F" flags="0x0">\n    <title>LDRXN</title>\n    <description>Maximum specified load</description>\n    <CATEGORYMEM index="0" category="14" />\n    <XDFAXIS id="x" uniqueid="0x0">\n      <EMBEDDEDDATA mmedtypeflags="0x02" mmedaddress="0x1DCD4" mmedelementsizebits="16" mmedcolcount="16" mmedmajorstridebits="16" mmedminorstridebits="0" />\n      <units>RPM</units>\n      <indexcount>16</indexcount>\n      <decimalpl>0</decimalpl>\n      <outputtype>2</outputtype>\n      <embedinfo type="1" />\n      <datatype>0</datatype>\n      <unittype>0</unittype>\n      <DALINK index="0" />\n      <MATH equation="0.250000 * X">\n        <VAR id="X" />\n      </MATH>\n    </XDFAXIS>\n    <XDFAXIS id="y" uniqueid="0x0">\n      <EMBEDDEDDATA mmedelementsizebits="16" mmedmajorstridebits="-32" mmedminorstridebits="0" />\n      <units>-</units>\n      <indexcount>1</indexcount>\n      <outputtype>4</outputtype>\n      <datatype>0</datatype>\n      <unittype>0</unittype>\n      <DALINK index="0" />\n      <LABEL index="0" value="-" />\n      <MATH equation="X">\n        <VAR id="X" />\n      </MATH>\n    </XDFAXIS>\n    <XDFAXIS id="z">\n      <EMBEDDEDDATA mmedtypeflags="0x02" mmedaddress="0x1DCF4" mmedelementsizebits="16" mmedrowcount="1" mmedcolcount="16" mmedmajorstridebits="0" mmedminorstridebits="0" />\n      <units>%</units>\n      <decimalpl>2</decimalpl>\n      <min>0.000000</min>\n      <max>255.000000</max>\n      <outputtype>1</outputtype>\n      <MATH equation="0.023438 * X">\n        <VAR id="X" />\n      </MATH>\n    </XDFAXIS>\n  </XDFTABLE>\n  '

if __name__ == "__main__":
    try: raise SystemExit(main())
    except (BBGError, OSError, ValueError, struct.error, ET.ParseError) as ex:
        print(f"[ERROR] {ex}",file=sys.stderr);raise SystemExit(2)
    except KeyboardInterrupt: raise SystemExit(130)
