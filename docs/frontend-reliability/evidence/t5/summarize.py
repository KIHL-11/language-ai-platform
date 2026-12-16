import json,sys
rows=[json.loads(l) for l in open(sys.argv[1])]
steps=[]
[steps.append(r['step']) for r in rows if r['step'] not in steps]
for proj in sorted({r['project'] for r in rows}):
  print('==',proj)
  for st in steps:
    rs=[r for r in rows if r['project']==proj and r['step']==st]
    if st=='Dictionary popover':
      for r in rs: print('  POP',r['width'],r.get('opened'),r.get('reason') or '',r.get('rect'),'outX',r.get('outsideX'),'outY',r.get('outsideY'),'docOvf',r.get('documentOverflowPx'))
      continue
    ov={r['width']:r['document']['overflowPx'] for r in rs if r['document']['overflowPx']>0}
    offs={}
    for r in rs:
      for o in r['offenders']:
        offs.setdefault(o['path'][-70:]+' |'+o['text'][:25],(o['width'],o['class'][:70]))
    hdr={r['width']:r['header']['height'] for r in rs}
    print(f"  {st:36s} overflow={ov} hdr320={hdr.get(320,hdr.get(min(hdr)))} below24={rs[0]['targets']['below24Count']} below44={rs[0]['targets']['below44Count']} zoom={len(rs[0]['zoomOnFocus'])} scrollers={[ (s['path'][-35:],s['overflowX'],s['overflowY'],s['clientWidth'],s['scrollWidth'],s['clientHeight'],s['scrollHeight']) for s in rs[0]['scrollers']]} clip={[ (c['path'][-35:],c['clientWidth'],c['scrollWidth']) for c in rs[0]['clippedContent']]}")
    for k,v in list(offs.items())[:4]: print('      offender',k,v)
