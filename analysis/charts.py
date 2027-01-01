import collections, math, csv, json, re
import xml.etree.ElementTree as ET
from core import *
from html import escape
O.mkdir(parents=True, exist_ok=True)
navy='#172D48';gray='#445978';blue='#1553CD';rust='#C33E0F';purple='#733BDC';teal='#008678';green='#00B59F';gold='#FFAF00'; grid='#CFD9E5';lighter='#ECF2F8';white='#FFFFFF';ink='#284565'
w=1200
def start(name,h):
 global out,f;f=name;out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="{h}" viewBox="0 0 1200 {h}" font-family="Arial">']
 rect(0,0,1200,h,white)
def put(t):out.append(t)
def finish():
 if f=='G2':
  out.append('<a href="https://www.openstreetmap.org/copyright"><text x="10" y="872" fill="#445978" font-size="12">Road geometry © OpenStreetMap contributors</text></a>')
 (O/(f+'.svg')).write_text(''.join(out)+'</svg>',encoding='utf8')
def text(x,y,s,z=20,c=navy,b=0,a='start'):
 put(f'<text x="{x:.2f}" y="{y:.2f}" fill="{c}" font-weight="{700 if b else 400}" text-anchor="{a}" font-size="{z}">{escape(str(s))}</text>')
def mid(x,y,s,*args):text(x,y,s,*args,a='middle')
def end(x,y,s,*args):text(x,y,s,*args,a='end')
def title(x,y,k,s):text(x,y,k,28,navy,1);text(x+36,y,s,24,navy,1)
def line(x,y,x2,y2,c=grid,width=2,dash='none'):put(f'<path d="M{x},{y}L{x2},{y2}" stroke="{c}" stroke-width="{width}" stroke-dasharray="{dash}"/>')
def rect(x,y,w,h,c,o=1):put(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}" opacity="{o}"/>')
def dot(x,y,c,r=7,sc='white',o=1):put(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}" stroke="{sc}" stroke-width="1.6" opacity="{o}"/>')
def path(p,c,width=3,fill='none',o=1,dash='none'):
 put(f'<path d="M'+ ' '.join('%.2f,%.2f'%(x,y) for x,y in p)+f'" fill="{fill}" stroke="{c}" stroke-width="{width}" opacity="{o}" stroke-dasharray="{dash}" stroke-linejoin="round"/>')
def diamond(x,y,c,n=9):path([(x-n,y),(x,y-n),(x+n,y),(x,y+n),(x-n,y)],white,1.3,c)
def errbar(x,l,u,y,c):
 line(x(l),y,x(u),y,c,3);line(x(l),y-8,x(l),y+8,c);line(x(u),y-8,x(u),y+8,c)
def axis(l,r,t,b,lo,hi,ticks,xt=8):
 x=lambda i:l+(r-l)*i/32
 y=lambda v:b-(v-lo)/(hi-lo)*(b-t)
 for v in ticks:
  line(l,y(v),r,y(v),grid if v!=0 else '#99AEC4',1.7);end(l-12,y(v)+6,f'{v:,}',18,gray)
 for j in range(0,33,xt or 8):
  line(x(j),b,x(j),b+6,gray,1)
  if xt:mid(x(j),b+30,hm(j*15),18,gray)
 return x,y
def curve(x,y,a,c,d='none',band=False):
 a=np.atleast_2d(a)
 if band:path([(x(i),y(v))for i,v in enumerate(a.min(0))]+[(x(i),y(v))for i,v in list(enumerate(a.max(0)))[::-1]],'none',0,c,.145)
 path([(x(i),y(v))for i,v in enumerate(a.mean(0))],c,4,'none',1,d)
def legend(x,y,c,txt,d='none',sz=20):
 line(x,y-7,x+42,y-7,c,4,d);text(x+52,y,txt,sz,navy,1)
edges,sites=js(W/'map.json')
def roadplot(xy,occupied={},lw=1):
 pal=['#C4D0DE','#FFB600','#EF7712','#CF3D22','#A61C4F','#710F64','#37094C']
 groups=[[]for i in pal]
 for name,seq in edges.items():
  r=occupied.get(name,0)
  g=0 if r<=0 else min(6,1+int(r*5))
  groups[g].append('M'+' '.join('%.2f,%.2f'%xy(*p) for p in seq))
 for i,v in enumerate(groups):
  if v:put(f'<path d="{" ".join(v)}" fill="none" stroke="{pal[i]}" stroke-width="{lw*(.86 if i==0 else 1.75)}" stroke-linejoin="round"/>')
def comp(x,y,f):
 line(x,y+20,x,y-6,navy,2);path([(x,y-14),(x-6,y+1),(x+6,y+1),(x,y-14)],navy,1,navy);mid(x,y+43,'N',17,navy,1)
 line(x-12,y+f*7900,x-12+2000*f,y+f*7900,navy,3);text(x-13,y+f*7900-9,'2 km',17,navy,1)
def accuracy():
 start('F5',732)
 title(10,31,'a','Frequency of each traffic state');title(561,31,'b','Modal prediction by observed state')
 for x,c,s in [(16,gray,'NIST'),(186,blue,'PDAT mode')]:
  rect(x,65,25,14,c);text(x+36,79,s,20,c)
 for i,n in enumerate(['Flowing','Congested','Obstructed','Stopped','Hazard-related stop']):
  y=116+i*52;text(15,y+16,f'{i+1}  {n}',17 if i==4 else 19,navy,i==3)
  for j,(v,c) in enumerate([(cm.sum(1)[i],gray),(cm.sum(0)[i],blue)]):
   rect(205,y-9+j*20,v*.445,15,c);text(211+v*.445,y+5+j*20,v,18,c,1)
  end(667,y+17,'NIST '+str(i+1),20,gray)
  for j,v in enumerate(cm[i]):
   x=680+82*j;cc=blue if i==j else rust if j==3 else lighter
   rect(x,y-15,79,49,cc);mid(x+40,y+17,v,21,navy if cc==lighter else white,cc!=lighter)
  mid(1147,y+17,cm.sum(1)[i],21,navy,1)
 for i,v in enumerate([1,2,3,4,5,'Total']):mid(720+82*i+(15 if i==5 else 0),80,v,20,gray,1)
 line(10,367,1190,367);title(10,402,'c','Mean absolute error in traffic categories')
 for j,s in enumerate(['Window','Records','Rule','PDAT','Always stopped']):
  (text if not j else end)([12,390,645,892,1180][j],440,s,20,[gray,gray,gray,blue,rust][j],1)
 rect(6,450,1186,34,lighter)
 for i,q in enumerate(win):
  y=475+i*33;text(12,y,['Full period','Before 08:15','08:15 onward','08:30–12:30'][i],20,navy,i==0)
  for j,v in enumerate(q[:4]):end([390,645,892,1180][j],y,f'{v:.4f}' if j else v,20,[gray,navy,blue,rust][j],i==0)
 line(10,590,1190,590);title(10,625,'d','Summed error relative to a constant prediction of stopped traffic')
 for i,c in enumerate([blue,rust]):
  v=win[i+1][-2];rect(455+min(0,v)*10,644,abs(v)*10,40,c);mid(455+v*5,672,f'{v:+.2f}'.replace('-','−'),22,white,1)
  mid(455+v*5,715,['Before 08:15','08:15 onward'][i],20,gray)
 line(455,635,455,694,navy);text(915,672,'Net difference',20,navy,1);end(1182,672,f"{win[0][-2]:+.2f}".replace("-","−"),23,blue,1);text(915,713,f'{len(obs):,} observations',19,gray)
 finish()

# Figure 6 uses named SVG groups and carries the plotted values in the vector file.
def _number(value, places=6):
    return f"{value:.{places}f}".rstrip("0").rstrip(".")


def _element(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {
        k.replace("_", "-"): v if isinstance(v, str) else _number(v)
        for k, v in attrs.items() if v is not None
    })


def _label(group, x, y, value, size, color=navy, anchor="start", bold=True):
    label = _element(group, "text", x=x, y=y, font_size=size,
                     font_weight=700 if bold else 400, text_anchor=anchor, fill=color)
    if "  " in value:
        label.set("xml:space", "preserve")
    label.text = value


def _demand_panel(svg, index, title, column, limit, tick_step, tick_labels,
                  heading, metric, change):
    """Draw one time series panel on the submission artboard."""
    key = "abc"[index]
    panel = _element(svg, "g", id=f"panel-{key}", transform="translate(-15 -52.5)")
    styles = {"PD": (purple, "3.3528 7.8232"), "PDA": (rust, "14.5288 6.7056"),
              "PDAT": (blue, None)}
    # The source plots are 732 by 166 units, spaced 262 units apart.
    scale = 1.1176
    offset = index * 262 * scale
    bottom = 236 + index * 262

    def position(value):
        return bottom - 166 * value / limit

    def rule(parent, x1, y1, x2, y2, color, width, dash=None):
        _element(parent, "line", x1=x1, y1=y1, x2=x2, y2=y2, stroke=color,
                 stroke_width=width, stroke_linejoin="round", fill="none", stroke_dasharray=dash)

    headings = _element(panel, "g", id=f"{key}-headings")
    _label(headings, 25.2984, 88.4818 + offset, key, 31.2928)
    _label(headings, 65.532, 88.4908 + offset, title, 26.8224)
    if key == "a":
        legend = _element(panel, "g", id="a-legend")
        for j, (name, (color, dash)) in enumerate(styles.items()):
            x = 596.392 + j * 123 * scale
            rule(legend, x, 81.8388, x + 42 * scale, 81.8388, color, 4.4704, dash)
            _label(legend, x + 52 * scale, 89.6172, name, 22.352)

    axes = _element(panel, "g", id=f"{key}-axes")
    for j, baseline in enumerate(tick_labels):
        tick = j * tick_step
        y = round(52.7812 + scale * position(tick), 4)
        rule(axes, 121.412, y, 939.4952, y, grid if tick else "#99AEC4", 1.8999)
        _label(axes, 108.0008, baseline, f"{tick:,}", 20.1168, gray, "end", False)
    minutes = list(range(0, 481, 15))
    xs = [95 + 732 * minute / 480 for minute in minutes]
    times = [hm(minute) for minute in minutes]
    for x, time in zip(xs[::8], times[::8]):
        x = 15.24 + x * scale
        rule(axes, x, 316.5348 + offset, x, 323.2404 + offset, gray, scale)
        _label(axes, x, 350.0226 + offset, time, 20.1168, gray, "middle", False)
    if key == "c":
        _label(axes, 527.1008, 963.5827, "Local time on 8 November 2018",
               21.2344, gray, "middle", False)

    bands = _element(panel, "g", id=f"{key}-ranges")
    means = _element(panel, "g", id=f"{key}-means")
    summary = _element(panel, "g", id=f"{key}-summary")
    _label(summary, 1008.7864, 124.2607 + offset, heading, 23.4696)
    for j, (name, (color, dash)) in enumerate(styles.items()):
        series = ts[ts.arm == name].pivot(index="seed", columns="minute", values=column)
        values = series.loc[ids, minutes].to_numpy()
        if not np.isfinite(values).all():
            raise ValueError(f"Missing {column} values for {name}")
        # The print layout scales each range polygon about its own top edge.
        bounds = np.concatenate([values.min(0), values.max(0)[::-1]])
        ys = np.round(position(bounds), 2)
        top = ys.min()
        origin = round(52.7812 + top * scale, 4)
        points = " ".join(
            f"{_number(15.24 + scale * round(x, 2), 4)},{_number(origin + scale * (y - top), 4)}"
            for x, y in zip(xs + xs[::-1], ys)
        )
        _element(bands, "polygon", id=f"{key}-{name}-range", fill=color,
                 fill_opacity=0.145, points=points)
        avg = values.mean(0)
        points = " ".join(
            f"{_number(15.24 + scale * x, 4)},{_number(52.7812 + scale * position(v), 4)}"
            for x, v in zip(xs, avg)
        )
        _element(means, "polyline", id=f"{key}-{name}-mean", points=points, stroke=color,
                 stroke_width=4.4704, stroke_linejoin="round", fill="none", stroke_dasharray=dash,
                 data_values=",".join(_number(v) for v in avg), data_times=",".join(times))
        value = M[name][metric].mean()
        y = 168.9647 + offset + 33 * scale * j
        _label(summary, 1008.7864, y, name, 23.4696, color)
        _label(summary, 1339.596, y, hm(value) if metric == "median_release" else f"{value:,.0f}",
               23.4696, navy, "end")
    _label(summary, 1008.7864, 296.3755 + offset, "PDA → PDAT", 21.2344, gray, bold=False)
    _label(summary, 1008.7864, 335.4871 + offset, change, 23.4696, blue)


def _interruption_panel(svg):
    """Use within-run maxima and paired differences from Supplementary Table S8c."""
    group = _element(svg, "g", id="interruption-comparison",
                     transform="translate(9 935) scale(1.20363636)")
    panel = _element(group, "g", font_family=svg.get("font-family"), stroke_linejoin="miter",
                     stroke_linecap="butt", id="panel-d")
    dark, axis_color, guide = "#142238", "#38516A", "#C6D2E0"
    colors = {"pda": "#CA390A", "pdat": "#164FD3", "INT": "#00856D"}
    names = {"pda": "PDA", "pdat": "PDAT", "INT": "Interrupted PDAT"}
    peaks = {arm: urg[arm].peak for arm in names}  # core.separate indexes by seed
    reference = peaks["pda"].mean()

    def rule(parent, x1, y1, x2, y2, color=guide, width=1.25, dash=None):
        _element(parent, "line", x1=x1, y1=y1, x2=x2, y2=y2, stroke=color,
                 stroke_width=width, fill="none", stroke_dasharray=dash)

    def marker(parent, x, y):
        points = [(x, y - 10), (x + 10, y), (x, y + 10), (x - 10, y)]
        _element(parent, "polygon", points=" ".join(f"{_number(a)},{b}" for a, b in points),
                 fill=colors["INT"], stroke=white, stroke_width=1.5)

    def peak_x(value):
        return 264 + (value - 5000) * 178 / 3600

    def delta_x(value):
        return 691 + value * 385 / 2700

    titles = _element(panel, "g", id="d-headings")
    _label(titles, 1, 28, "d", 28, dark)
    _label(titles, 33, 28, "Mean peak accumulation (vehicles)", 23, dark)
    rule(titles, 563, 10, 563, 210)
    _label(titles, 586, 28, "Increase with interruption (vehicles)", 23, dark)

    left = _element(panel, "g", id="d-peak-axis")
    for tick in range(5000, 9000, 1000):
        x = peak_x(tick)
        rule(left, x, 51, x, 178)
        _label(left, x, 206, f"{tick:,}", 17, axis_color, "middle", False)
    rule(left, 264, 179, 442, 179)
    ref_x = peak_x(reference)
    rule(left, ref_x, 46, ref_x, 179, colors["pda"], 1.8, "5 4")
    for j, (arm, name) in enumerate(names.items()):
        value = peaks[arm].mean()
        x, y, color = peak_x(value), 66 + 48 * j, colors[arm]
        row = _element(panel, "g", id="d-peak-" + name.replace(" ", "-"), data_mean=value)
        _label(row, 26, y + 6, name, 18.6, color)
        _label(row, 241, y + 6, f"{value:,.0f}", 19, dark, "end")
        if arm == "pda":
            _element(row, "rect", x=x-7, y=y-7, width=14, height=14,
                     fill=color, stroke=white, stroke_width=1.5)
            change = "Reference"
        else:
            rule(row, ref_x, y, x, y, color, 4)
            if arm == "pdat":
                _element(row, "circle", cx=x, cy=y, r=8, fill=color, stroke=white, stroke_width=1.5)
            else:
                marker(row, x, y)
            change = f"{100 * (value / reference - 1):+.1f}%".replace("-", "−")
        _label(row, 547, y + 6, change, 18.5, color, "end")

    right = _element(panel, "g", id="d-difference-axis")
    for tick in (0, 1000, 2000):
        x = delta_x(tick)
        rule(right, x, 46, x, 179, guide if tick else axis_color)
        _label(right, x, 206, f"{tick:,}", 17, axis_color, "middle", False)
    rule(right, 691, 179, 1076, 179)
    for arm, y in (("pda", 80), ("pdat", 144)):
        mean, low, high = ci(peaks["INT"] - peaks[arm])
        interval = f"{low:.2f},{high:.2f}"
        row = _element(panel, "g", id="d-difference-vs-" + names[arm],
                       data_mean=mean, data_interval95=interval)
        _label(row, 586, y + 6, "vs " + names[arm], 19, colors[arm])
        lo, hi = delta_x(round(low, 2)), delta_x(round(high, 2))
        rule(row, lo, y, hi, y, colors["INT"], 4)
        for x in (lo, hi):
            rule(row, x, y-9, x, y+9, colors["INT"], 2.5)
        marker(row, delta_x(mean), y)
        x, anchor = (hi + 21, "start") if arm == "pda" else (lo - 21, "end")
        _label(row, x, y + 6, f"{mean:+,.0f}  [{low:,.0f}, {high:,.0f}]", 19, dark, anchor)


def demand():
    def delta(metric, unit, places):
        u, v = (M[arm][metric].mean() for arm in ("PDA", "PDAT"))
        return f"{v-u:+,.0f} {unit} ({100*(v/u-1):+.{places}f}%)".replace("-", "−")

    difference = M["PDAT"].median_release.mean() - M["PDA"].median_release.mean()
    timing = "No change"
    if difference:
        timing = f"{abs(difference):g} min " + ("later" if difference > 0 else "earlier")
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width="156.2806mm",
                     height="141.0252mm", viewBox="0 0 1342 1211", version="1.1")
    svg.set("font-family", "Arial, Helvetica, sans-serif")
    ET.SubElement(svg, "title").text = "Figure 6. Activity persistence, interruption and network loading"
    ET.SubElement(svg, "desc").text = (
        "TRACE. Panels a–c show 15-minute means and run ranges for PD, PDA and PDAT. "
        "Panel d shows mean within-run peaks and paired differences with descriptive "
        f"95% intervals across {len(ids)} paired runs."
    )
    _element(svg, "rect", id="background", x=0, y=0, width=1342, height=1211, fill=white)
    _demand_panel(svg, 0, "Cumulative household releases", "released", 11000, 5000,
                  (323.2002, 238.8773, 154.5432), "Median release", "median_release", timing)
    _demand_panel(svg, 1, "Trips scheduled per 15 minutes", "scheduled", 2700, 1200,
                  (616.0114, 533.5548, 451.0983), "Mean total trips", "trips", delta("trips", "trips", 2))
    _demand_panel(svg, 2, "Vehicles on the network", "active", 8200, 4000,
                  (908.8226, 818.3193, 727.8273), "Mean peak vehicles", "peak", delta("peak", "vehicles", 1))
    _element(svg, "line", id="summary-divider", x1=962.4936, y1=50.5732, x2=962.4936, y2=869.774,
             stroke=grid, stroke_width=2.2352, stroke_linejoin="round", fill="none")
    _interruption_panel(svg)
    ET.indent(svg, space="  ")
    xml = ET.tostring(svg, encoding="UTF-8", xml_declaration=True)
    (O / "F6.svg").write_bytes(xml.replace(b" />", b"/>") + b"\n")


def ratio_chart():
 start('F7',725);title(9,32,'a','Generate trips under each policy configuration');end(1180,32,'Weighted error relative to Rule',19,gray)
 vals=[M[k].score.mean() for k in arms];x=lambda j:115+j*240;y=lambda v:82+(1-v)*520
 path([(x(j),y(v))for j,v in enumerate(vals)],navy,3)
 for j,(k,v,c) in enumerate(zip(arms,vals,[gray,ink,purple,rust,blue])):
  dot(x(j),y(v),c,10);mid(x(j),y(v)-23,f'{v:.4f}',21,c,1);mid(x(j),193,k,22,c,1)
  mid(x(j),221,['Reference','State + trigger','Initial exit','Action choice','Duration'][j],19,gray)
 line(10,244,1190,244);title(9,281,'b','Change only the release schedule');end(1180,281,f"{int(rep['pd'].trips.iloc[0]):,} fixed trips",21,gray,1)
 x=lambda v:382+460*(v-.91)/.09
 for j in range(4):
  v=.91+.03*j;line(x(v),304,x(v),417,navy if j==3 else grid,1.6,'6 6');mid(x(v),444,f'{v:.2f}',19,gray)
 for j,ref in enumerate(['pd','pda']):
  u,l,h=ci(rat(rep['pdat'],rep[ref]));y=332+j*60
  text(15,y+7,'PDAT timing / '+ref.upper()+' timing',21,navy,1);errbar(x,l,h,y,blue);dot(x(u),y,blue,9);end(1180,y+7,f'{u:.4f}  [{l:.4f}, {h:.4f}]',20,blue,1)
 line(10,468,1190,468);title(9,505,'c','Simplify one policy while retaining persistence')
 for a,b in [(14,'Change from full PDAT'),(465,'Release time changed'),(879,'Error ratio and interval')]:text(a,553,b,20,gray,1)
 for j,k in enumerate(['no_action_history','action_marginal_duration']):
  z=tb('controls','household_release');t=z[z.candidate==k];u,l,h=ci(t.direct_ratio);p=t.changed_pct.mean();y=601+55*j
  text(14,y,['Omit previous action from A','Condition T on activity alone'][j],21,navy)
  rect(466,y-19,p*4.5,22,teal);text(480+p*4.5,y,f'{p:.1f}%',20,teal,1);end(1180,y,f'{u:.4f}  [{l:.4f}, {h:.4f}]',20,navy,1)
 text(14,704,'Brackets show descriptive 95% intervals. A ratio below 1 indicates lower error for the candidate.',19,gray)
 finish()
def interventions():
 start('F8',929);title(9,30,'a','Change in the share of trips reaching an exit by 14:30');end(1190,30,'Percentage points',19,gray)
 x=lambda v:411+(v+5)*44
 for j in range(-4,11,2):
  line(x(j),55,x(j),535,gray if j==0 else grid,1.7,'6 5' if j==0 else 'none');mid(x(j),558,str(j).replace('-','−'),19,gray)
 labs=['Earlier government notification','Later government notification','Regional departure delays','Official response in 30 min','Official response in 75 min','Closures 30 min earlier','Closures 30 min later','Remove category 6 closures']+['Main-road supply +'+str(k)+'%'for k in [10,20,30,50]]
 order=['warning_issue_early30', 'warning_issue_late30', 'staged_east_first', 'pickup_fast', 'pickup_slow', 'block_early30', 'block_late30', 'class6_blockage_prevented', 'main_roads_capacity_plus_10', 'main_roads_capacity_plus_20', 'main_roads_capacity_plus_30', 'main_roads_capacity_plus_50']
 for j,i in enumerate(order):
  a=intv[i];v,l,h=ci(a.exit_pct-intv['base'].exit_pct);y=72+39*j+(12 if j>=8 else 0)
  c=rust if j<2 else blue if j in [3,4] else purple if j>=8 else gray
  text(13,y+7,labs[j],20,navy,j in [0,1,11]);errbar(x,l,h,y,c);dot(x(v),y,c,9)
  end(1184,y+7,f'{v:+.2f}'.replace('-','−'),20,c,1)
 line(10,371,1190,371)
 line(10,576,1190,576);title(9,616,'b','Cumulative entry difference');title(610,616,'c','Change from the intervention baseline')
 text(12,641,'Successful first attempts (vehicles)',18,gray)
 xx=lambda i:87+(i-4)*460/13;yy=lambda v:708-v*.132
 for k in [-1000,-500,0,250]:
  line(88,yy(k),548,yy(k),grid if k else gray,1.4);end(79,yy(k)+5,str(k).replace('-','−'),17,gray)
 for j,k in enumerate(['warning_issue_early30','warning_issue_late30']):
  a=(np.load(W/(k+'.npy'))[:,0]-np.load(W/'base.npy')[:,0]).mean(0)
  c=[blue,rust][j];path([(xx(i),yy(a[i]))for i in range(4,18)],c,3.6,'none',1,['none','9 5'][j])
  for i in [8,13]:dot(xx(i),yy(a[i]),c,6)
 for i in [4,8,13,17]:mid(xx(i),877,hm((i+1)*15),18,gray)
 legend(34,901,blue,'Earlier government','none',18);text(86,921,'notification (−30 min)',18,navy,1);legend(292,901,rust,'Later government','9 5',18);text(344,921,'notification (+30 min)',18,navy,1)
 line(586,598,586,920)
 for j,k in enumerate(['Scenario','T50 (min)','Peak (vehicles)']):
  (text if j==0 else end)([620,962,1183][j],675,k,19,gray,1)
 for j,k in enumerate(['warning_issue_early30','warning_issue_late30','main_roads_capacity_plus_50']):
  y=731+j*60;a=intv[k];b=intv['base'];c=[blue,rust,purple][j]
  if j%2==0:rect(612,y-34,581,48,lighter)
  if j<2:
   text(620,y-11,['Earlier government','Later government'][j],21,c,1);text(620,y+11,'notification',21,c,1)
  else:text(620,y,'Supply +50%',21,c,1)
  for col,X in [('T50',962),('peak',1183)]:end(X,y,f'{(a[col]-b[col]).mean():+,.1f}'.replace('-','−'),21,c,1)
 text(620,914,'Negative values indicate an earlier T50 or a lower peak.',18,gray)
 finish()
def assistance():
 start('F9',755);title(9,32,'a','Household status at 14:30 under official pickup assistance')
 for j,(s,c) in enumerate(zip(['Awaiting pickup','Picked up, short of exit','Reached an exit'],[gold,green,blue])):
  x=14+j*397;rect(x,62,370,8,c);mid(x+185,108,s,22,navy,1)
 line(10,137,1190,137);title(9,175,'b','Mean household counts by response time');end(1188,175,'Same assigned households within each pair',19,gray)
 for i,k in enumerate(['pickup_fast','base','pickup_slow']):
  yy=223+i*58;v=intv[k];x=404
  text(15,yy+9,['30 min','45 min (baseline)','75 min'][i],21,navy,i==1)
  for j,c in enumerate([gold,green,blue]):
   q=v['pickup_official_'+['assigned_not_picked_up','served_not_exited','exited'][j]].mean();w=q*7.7
   rect(x,yy-18,w,41,c);mid(x+w/2 if j else 339,yy+9,f'{q:.2f}',20,navy if j<2 else white,1)
   if j==0:line(373,yy,401,yy,'#AC7300',1.7)
   x+=w
 line(10,388,1190,388);text(14,429,'Paired change in household counts when response time increases from 45 to 75 minutes',23,navy,1)
 for j,(s,m,lo,hi,ticks,c) in enumerate([('Awaiting pickup','assigned_not_picked_up',-1,4,range(-1,5),'#C57B00'),('Reached an exit','exited',-20,10,range(-20,11,5),blue)]):
  xx=14+601*j;title(xx,482,'cd'[j],s);x=lambda i:xx+43+467*(i-lo)/(hi-lo);k='pickup_official_'+m;z=intv['pickup_slow'][k]-intv['base'][k]
  for i in ticks:
   line(x(i),509,x(i),651,navy if i==0 else grid,1.3,'6 5');mid(x(i),683,str(i).replace('-','−'),18,gray)
  for v,n in z.value_counts().items():
   for ii in range(n):dot(x(v),620-ii*5.6,c,3.7,white,.92)
  line(x(lo),633,x(hi),633,grid,1.5)
  diamond(x(z.mean()),635,navy,10)
  text(xx+10,731,'Mean '+f'{z.mean():+.2f}'.replace('-','−'),20,navy,1)
  end(xx+550,731,f'{sum(z<0)} lower   {sum(z==0)} equal   {sum(z>0)} higher',18,gray)
 finish()
def mix(c1,c2,t):
 a,b=[[int(c[i:i+2],16)for i in [1,3,5]]for c in [c1,c2]]
 return '#'+''.join(f'{round(x+(y-x)*t):02x}' for x,y in zip(a,b))
def tealred(q):
 return mix('#FFFFFF',('#006D66' if q>=0 else '#A13914'),min(1,(abs(q)/3)**.55))
def literature():
 start('G1',828);title(9,33,'a','Composite traffic error');title(704,33,'b','Category MAE by spatial view')
 names={'rule': 'Rule', 'pdat': 'TRACE–PDAT', 'pishahang2025_wise_epif_poisson': 'WiSE E-PIF', 'agentsoz2023_castlemaine': 'AgentSoz', 'grajdura2022': 'Grajdura', 'iabwem2022_zero': 'I-ABWEM · zero delay', 'iabwem2022_rayleigh': 'I-ABWEM · Rayleigh', 'beloglazov2016_dynamic': 'Beloglazov · dynamic', 'beloglazov2016_static_basin': 'Beloglazov · Basin', 'beloglazov2016_static_tremont': 'Beloglazov · Tremont', 'beloglazov2016_static_montrose': 'Beloglazov · Montrose', 'roxborough2023_gate_observed': 'Roxborough · gate', 'roxborough2023_self_reported': 'Roxborough · self-report'}
 text(12,90,'Configuration',19,navy,1);end(664,90,'Mean',19,navy,1);mid(405,90,'Relative to Rule',18,gray)
 for k,s in enumerate(['Junctions','Segments','Corridors','Calibration','Diagnostic']):mid(729+103*k,90,s,17,gray,1)
 x=lambda q:280+305*(q-.75)/1.75
 for v in [1,1.5,2,2.5]:line(x(v),104,x(v),726,gray if v==1 else grid,1.4,'4 4');mid(x(v),747,f'{v:.1f}',17,gray)
 for i,(name,t) in enumerate(sorted(((label,lit[k]) for k,label in names.items()),key=lambda z:z[1].score.mean())):
  y=126+i*47;cc=teal if i==0 else gray if i==1 else '#804933'
  if i<2:rect(6,y-21,660,44,'#D7EEE9' if not i else lighter,.65)
  text(12,y+6,name,19,teal if not i else navy,i<=1)
  for j,v in enumerate(t.score):dot(x(v),y+((j%7)-3)*3,cc,3,'none',.36)
  m,l,h=ci(t.score);errbar(x,l,h,y,cc);diamond(x(m),y,cc,8);end(662,y+6,f'{m:.3f}',19,cc,1)
  for j,v in enumerate(t[cols].mean()):
   X=680+103*j;rect(X,y-22,101,45,mix('#F2F8FA','#0C436D',min(1,v/2.6)));mid(X+50,y+6,f'{v:.2f}',19,white if v>1.45 else navy)
 text(14,784,'Points show runs. Diamonds and bars show means and descriptive 95% intervals.',19,gray)
 text(14,815,'Darker cells indicate larger errors. Note S7 reports the check with common segment and corridor cut points.',19,gray)
 finish()
def heat(x,y,w,h,a,b):
 dif=err[a].mean(axis=0)-err[b].mean(axis=0)
 for j,r in enumerate(roadlist):
  sel=obs.road==r;yy=y+j*h
  end(x-12,yy+h*.5+6,f'{r}  ({sum(sel)})',18,navy)
  for i,v in enumerate(range(30,451,15)):
   z=dif[sel&(obs.minute==v)]
   rect(x+i*w,yy,w+.22,h+.22,tealred(z.mean())if len(z)else '#CDD6DF')
 for i in range(0,29,4):mid(x+(i+.5)*w,y+9*h+26,hm(30+i*15),18,gray)
def cb(x,y,w):
 for j in range(180):rect(x+w*j/180,y,w/180+.4,15,tealred((j-90)/30))
 for v in [-3,-2,-1,0,1,2,3]:mid(x+(v+3)*w/6,y+37,str(v).replace('-','−'),17,gray)
 rect(x+w/2-81,y-33,22,19,'#CDD6DF');text(x+w/2-51,y-17,'No observation',17,gray)
def spatial():
 start('G2',882)
 title(8,32,'a','Difference by intersection');title(519,32,'b','Mean absolute error by window start')
 xy=lambda a,b:(246+(a-619045)*.051,298-(b-4402410)*.051)
 rect(12,70,462,460,'#F7F9FB');roadplot(xy,{},1);comp(42,93,.043);line(30,93+.043*7900,132,93+.043*7900,navy,3)
 # Two road IDs can share a crossing. Draw one semicircle per road.
 groups=collections.defaultdict(list)
 for key,p in sites.items():groups[tuple(p)].append(key)
 for p,keys in groups.items():
  cx,cy=xy(*p)
  assert len(keys) in (1,2)
  for index,k in enumerate(sorted(keys)):
   sel=obs.site==k
   gain=err['Rule'][:,sel].mean()-err['PDAT'][:,sel].mean()
   road=obs.loc[sel,'road'].iloc[0]
   radius=2.15*np.sqrt(sum(sel))
   put(f'<g data-site="{k}"><title>{escape(str(road))} · {k} · n={sum(sel)} · MAE reduction {gain:+.4f}</title>')
   if len(keys)==1:
    dot(cx,cy,tealred(gain),radius,gray)
   else:
    put(f'<path d="M{cx} {cy-radius} a{radius} {radius} 0 0 {index} 0 {2*radius}Z" fill="{tealred(gain)}" stroke="{gray}" stroke-width=".85"/>')
   put('</g>')
 text(14,553,'Split marks show two roads at one crossing.',17,gray)

 mid(245,579,'Observations per location',19,gray)
 for i,n in enumerate([5,15,25]):dot(97+i*115,613,white,2.15*np.sqrt(n),gray);text(118+i*115,620,n,18,gray)
 x=lambda j:631+535*j/28
 y=lambda v:254-46*v
 for j in range(4):line(x(0),y(j),x(28),y(j));end(x(0)-15,y(j)+6,j,17,gray)
 for j,a in enumerate(['Rule','PDAT']):
  cc=[gray,teal][j];legend(615+144*j,80,cc,a,'none',18)
  for seq in [[0],list(range(3,29))]:
   t=np.array([err[a][:,obs.minute==30+15*m].mean(1) for m in seq])
   path([(x(m),y(k.min())) for m,k in zip(seq,t)]+[(x(m),y(k.max()))for m,k in list(zip(seq,t))[::-1]],'none',0,cc,.14)
   path([(x(m),y(k.mean())) for m,k in zip(seq,t)],cc,2.8)
   for m,k in zip(seq,t):dot(x(m),y(k.mean()),cc,3.6,'none')
 rect(913,64,27,18,'#CFDFDC');text(951,80,'Run range',18,gray)
 for j in range(29):
  v=sum(obs.minute==30+15*j);rect(x(j)-7,336-v,14,v,'#94A9BC')
  if j%4==0:mid(x(j),359,hm(30+15*j),17,gray)
 end(612,300,'Records',17,gray);end(612,330,'0–51',16,gray)
 title(519,407,'c','Difference by road and time')
 heat(654,433,17.9,26,'Rule','PDAT')
 text(73,782,'Higher error under PDAT',19,rust,1);end(1126,782,'Lower error under PDAT',19,teal,1);cb(75,802,1050)
 finish()
 start('G3',723)
 for j,(a,b) in enumerate([('PD','PDA'),('PDA','PDAT')]):
  y=32+j*310;title(10,y,'ab'[j],['Adding action choice (PD to PDA)','Adding activity duration (PDA to PDAT)'][j]);heat(194,y+21,33.25,24,a,b)
 text(75,649,'Higher error after addition',19,rust,1);end(1125,649,'Lower error after addition',19,teal,1);cb(75,667,1050)
 finish()
def profiles():
 start('G4',805)
 for i,(ts1,labels,arrs,ticks) in enumerate([
 ('Household states',['Released','Preparing','Awaiting pickup'],[t0.released,t0.preparing,[json.loads(q).get('WAITING_FOR_PICKUP',0) for q in beh.status_counts_json]],[0,5000,10000]),
 ('Vehicle trips per 15 minutes',['Entries','Exits'],[[0]+road.new_departures.tolist(),[0]+road.new_escaped.tolist()],[0,1000,2000]),
 ('Active trips and cumulative exits',['On network','Exited to date'],[t0.active,t0.exits],[0,8000,16000]),
 ('Cumulative exit share (%)',['Base','Earlier government notification','Supply +50%'],[np.hstack([np.zeros((50,1)),np.load(W/(k+'.npy'))[:,1]])for k in ['base','warning_issue_early30','main_roads_capacity_plus_50']],[0,50,100])]):
  l=9+(i%2)*602;top=33+(i//2)*392;title(l,top,'abcd'[i],ts1)
  x,y=axis(l+80,l+544,top+95,top+302,0,ticks[-1]*1.08,ticks,8)
  pos=l+2
  for j,a in enumerate(arrs):
   c=([blue,teal] if i==1 else [purple,teal]if i==2 else [blue,rust,purple])[j];d=['none','12 6','4 5'][j]
   if i==3 and j==1:
    legend(pos,top+47,c,'Earlier government',d,18);text(pos+52,top+68,'notification (−30 min)',18,navy,1);pos+=269
   else:legend(pos,top+47,c,labels[j],d,18);pos+=9.1*len(labels[j])+72
   curve(x,y,a,c,d,i==3)
  mid(l+300,top+363,'Local time',18,gray)
 finish()
if __name__ == '__main__':
 accuracy();demand();ratio_chart();interventions();assistance();literature();spatial();profiles()
