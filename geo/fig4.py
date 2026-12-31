"""Figure 4 panels and time series."""
from plot4 import *
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgb

# Crop the bottom of a and top of b.
AB_WHITESPACE_TRIM = (24, 101)
PANEL_YLIMS = ((0, 940-AB_WHITESPACE_TRIM[0]), (940+AB_WHITESPACE_TRIM[1], 1795),
               (1845, 2270), (2270, 2753))
# Preserve relative panel heights.
HEIGHT_RATIOS = tuple(bottom-top for top,bottom in PANEL_YLIMS)
PANEL_GAP = 0.0

PANEL_LETTER_X = 32
PANEL_TITLE_X = 100
PANEL_TITLE_SIZE = 50
PANEL_TITLE_LINE_HEIGHT = 57

HOME_TITLE = 'Households at their\nassigned homes'
RELEASED = 'blue'
HELD = 'orange'
DIAMETER = 4.98

ROAD_TITLE = 'Vehicles relative to\nnominal link storage'
ROAD_COLORS = ('green', 'blue', 'yellow', 'orange', 'red')
ROAD_THRESHOLDS = (0.2, 0.4, 0.6, 0.8)
EMPTY = '#909090'
EMPTY_WIDTH = 1.79
MIN_WIDTH = 4
MAX_WIDTH = 6

CHART_LEFT = TILES[0][0]
CHART_RIGHT = TILES[-1][1]
AXIS_WIDTH = 6.0
FILL_ALPHA = (0.08, 0.60)
ENTRIES_COLOR = '#1555d5'
VEHICLES_COLOR = '#FF670B'
ENTRY_LABEL_LIFT = 40  # Additional canvas pixels above the peak in panel c only.


def panel_title(c,letter,y,title):
    c.text(PANEL_LETTER_X,y,letter,60,color=NAVY,bold=True)
    for i,line in enumerate(title.splitlines()):
        c.text(PANEL_TITLE_X,y+i*PANEL_TITLE_LINE_HEIGHT,line,PANEL_TITLE_SIZE,
               color=NAVY,bold=True)


def draw_a(c,ctx):
    panel_title(c,'a',494,HOME_TITLE)
    for y,label,color in [(620,'Released',RELEASED),(682,'Not yet released',HELD)]:
        c.rect(PANEL_TITLE_X,y-20,40,40,color)
        c.text(PANEL_TITLE_X+58,y,label,45,color=NAVY,bold=False)
    h=ctx.homes
    for i in range(3):
        t=ctx.times[i]
        c.text(TILES[i][0]+20,174,t,50,bold=True,color=NAVY)
        clip = frame(ctx.gis,c,i)
        x,y=project(ctx.gis,h.lon.to_numpy(),h.lat.to_numpy(),i)
        flag=(h.release<=minutes(t)).to_numpy()
        for pick,color,name in [(~flag,HELD,'held'),(flag,RELEASED,'released')]:
            dots=c.ax.scatter(x[pick],y[pick],s=(DIAMETER*50/DPI)**2,c=color,marker='o',
                              edgecolors='none',linewidths=0,zorder=c.z(), alpha=0.7)
            dots.set_gid('hh_'+t.replace(':','')+'_'+name)
            dots.set_clip_path(clip)
        c.text(COLS[i],879,f'{int(flag.sum()):,} households released',49,bold=False,color=NAVY,ha='center')



def draw_b(c,ctx):
    panel_title(c,'b',1240,ROAD_TITLE)
    labels = ('<0.2', '0.2–0.4', '0.4–0.6', '0.6–0.8', '≥0.8')
    for i,(color,label) in enumerate(zip(ROAD_COLORS,labels)):
        y = 1372+i*60
        c.rect(PANEL_TITLE_X,y-18,64,36,color)
        c.text(PANEL_TITLE_X+86,y,label,45,bold=False,color=SLATE)
    for i in range(3):
        t=ctx.times[i]
        clip = frame(ctx.gis,c,i,road=True)
        table=ctx.links[t].sort_values('ratio',kind='stable')
        values=np.clip(table.ratio.to_numpy(),0.,1.)
        paths=[]
        for geom in table.geometry:
            x,y=geom.xy
            paths.append(np.column_stack(project(ctx.gis,np.array(x),np.array(y),i,True)))
        bins = np.searchsorted(ROAD_THRESHOLDS,values,side='right')
        colors = [ROAD_COLORS[index] if value>0 else EMPTY for value,index in zip(values,bins)]
        width=np.where(values>0,MIN_WIDTH+(MAX_WIDTH-MIN_WIDTH)*values,EMPTY_WIDTH)
        lines=LineCollection(paths,colors=colors,linewidths=width*72/DPI,capstyle='round',
                             joinstyle='round',zorder=c.z())
        lines.set_gid('roads_'+t.replace(':',''))
        c.ax.add_collection(lines,autolim=False)
        lines.set_clip_path(clip)
        n=int(ctx.series.loc[t,'vehicles'])
        c.text(COLS[i],1742,f'{n:,} active vehicles',49,bold=False,color=NAVY,ha='center')


def draw_c(c,ctx):
    data = points(ctx,'entries')
    panel_title(c,'c',1945,'Successful first-\nattempt entries\nper 15 minutes')
    draw_curve(c,data,2199.45,1000,129,ENTRIES_COLOR,'entries',
               label_lift=ENTRY_LABEL_LIFT)
    t0 = peak(data)[0]
    t1 = peak(points(ctx,'vehicles'))[0]
    if t1 != t0:
        x0,x1 = xpos(t0),xpos(t1)
        c.line([x0,x0,x1,x1],[2205,2231,2231,2205],INK,5.1,solid_joinstyle='miter')
        delta = abs(t1-t0)
        label = '1 hour' if delta == 60 else f'{delta:g} min'
        c.text((x0+x1)/2,2250,label,39,bold=True,ha='center')


def draw_d(c,ctx):
    panel_title(c,'d',2441,'Vehicles on the\nnetwork')
    draw_curve(c,points(ctx,'vehicles'),2636.92,3000,128.75,
               VEHICLES_COLOR,'vehicles',show_clock=True)


def xpos(offset):
    return CHART_LEFT+(CHART_RIGHT-CHART_LEFT)*offset/480


def points(ctx,field):
    return [(minutes(t)-390,int(v)) for t,v in ctx.series[field].items()]


def peak(data):
    return max(data,key=lambda p:p[1])


def draw_curve(c,pts,base,step,dy,color,unit,*,show_clock=False,label_lift=0):
    pk_m,pk_val = peak(pts)
    if pk_val > 2*step:
        step = math.ceil(pk_val/200)*100
    top = base-2*dy
    for i in (1,2):
        y = base-i*dy
        c.line([CHART_LEFT,CHART_RIGHT],[y,y],GRID,2.0,solid_capstyle='butt')
    for i in (0,1,2):
        c.text(CHART_LEFT-24,base-i*dy-2,f'{i*step:,}',45.2,
               ha='right',color=SLATE)
    if show_clock:
        for t in range(0,480,60):
            c.text(xpos(t),2700,clock(t+390),47.25,ha='center',color=SLATE)
        c.text(CHART_RIGHT+28,2700,clock(870),47.25,ha='right',color=SLATE)

    xs = [xpos(t) for t,v in pts]
    ys = [base-v*dy/step for t,v in pts]
    if pk_val > 0:
        area = c.ax.fill_between(xs,ys,base,facecolor='none',edgecolor='none',zorder=c.z())
        rgba = np.ones((256,1,4))
        rgba[:,:,:3] = to_rgb(color)
        rgba[:,0,3] = np.linspace(*FILL_ALPHA,len(rgba))
        gradient = c.ax.imshow(rgba,extent=(xs[0],xs[-1],base,min(ys)),
                               origin='upper',aspect='auto',interpolation='bilinear',
                               zorder=c.z())
        gradient.set_clip_path(area.get_paths()[0],c.ax.transData)
        gradient.set_gid(f'gradient_{unit}')

    c.line(xs,ys,color,7,solid_capstyle='round',solid_joinstyle='round')
    x = xpos(pk_m)
    y = base-pk_val*dy/step
    c.line([x,x],[y,base],color,4.2,linestyle=(0,(3.3,1.8)))
    c.dot(x,y,18.4,color,'white',4.5)
    left = x > CHART_RIGHT-650
    c.text(x+(-55 if left else 54),y-35-label_lift,f'{clock(390+pk_m)}   {pk_val:,.0f} {unit}',
           50.3,color=color,bold=True,ha='right' if left else 'left')
    axis = c.line([CHART_LEFT,CHART_LEFT,CHART_RIGHT],[top,base,base],'#000',
                  AXIS_WIDTH,solid_capstyle='butt')
    axis.set_gid(f'axes_{unit}')


def draw_all(c,ctx):
    grid = c.fig.add_gridspec(4,1,left=0,right=1,bottom=0,top=1,
                             height_ratios=HEIGHT_RATIOS,hspace=PANEL_GAP)
    c.ax.remove()
    left,_,right,_ = c.box
    for i,draw in enumerate((draw_a,draw_b,draw_c,draw_d)):
        top,bottom = PANEL_YLIMS[i]
        c.ax = c.fig.add_subplot(grid[i,0],xlim=(left,right),ylim=(bottom,top),
                                 autoscale_on=False)
        c.ax.set_axis_off()
        draw(c,ctx)
