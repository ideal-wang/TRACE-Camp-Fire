"""Draw Figure 4 at 420 dpi and retain editable SVG text."""
from settings import *
import matplotlib

def select_font(font, directory=None):
    from matplotlib import font_manager as fm
    if directory:
        if not directory.is_dir():raise ValueError(directory)
        for f in directory.iterdir():
            if f.suffix.lower() in (".otf",".ttf"): fm.fontManager.addfont(str(f))
    names={f.name.lower():f.name for f in fm.fontManager.ttflist}
    if font=="auto":
        font=next(names[x] for x in ("arial","liberation sans","dejavu sans") if x in names)
    if font.lower() not in names: raise ValueError("Font unavailable: "+font)
    Canvas.selected_font=names[font.lower()]
    print("Font:",Canvas.selected_font)

def minutes(t):
    h,m=t.split(':')
    return 60*int(h)+int(m)

def clock(t):
    return f'{int(t)//60:02}:{int(t)%60:02}'

class Canvas:
    """Vector page using original pixel coordinates, x to the right and y down."""
    selected_font=None

    def __init__(self, box, *, dpi=DPI):
        from matplotlib import font_manager
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        names = {f.name for f in font_manager.fontManager.ttflist}
        self.font = self.selected_font or next((f for f in ('Arial','Liberation Sans','DejaVu Sans') if f in names), 'sans-serif')
        matplotlib.rcParams.update({'font.family':self.font, 'svg.fonttype':'none',
            'pdf.fonttype':42, 'path.simplify':False, 'image.composite_image':False,
            'axes.unicode_minus':False, 'savefig.bbox':None, 'savefig.pad_inches':0,
            'text.hinting':'auto', 'svg.hashsalt':'trace-figure-4'})
        l,t,r,b = box
        self.box = box
        self.export_dpi = dpi
        figsize = ((r-l+1e-5)/DPI, (b-t+1e-5)/DPI)
        self.fig = Figure(figsize=figsize, dpi=dpi, facecolor="white")
        FigureCanvasAgg(self.fig)
        self.ax = self.fig.add_axes((0,0,1,1), xlim=(l,r), ylim=(b,t), autoscale_on=False)
        self.ax.set_axis_off()
        self.order = 0

    def z(self):
        self.order += 1
        return self.order

    def text(self, x,y,s, px, *, bold=False, color=INK, ha='left', family=None, **kwargs):
        return self.ax.text(x,y,s, fontsize=px*TEXT_SCALE*72/DPI, fontfamily=family or self.font,
            color=color, weight='bold' if bold else 'normal', ha=ha, va='center',
            zorder=self.z(), **kwargs)

    def rect(self,x,y,w,h,face,edge='none',lw=1,**kw):
        from matplotlib.patches import Rectangle
        return self.ax.add_patch(Rectangle((x,y),w,h,fc=face,ec=edge,lw=lw*72/DPI,
            zorder=self.z(),**kw))

    def line(self,x,y,col,width=2,**kw):
        return self.ax.plot(x,y,color=col,lw=width*72/DPI,zorder=self.z(),**kw)[0]

    def dot(self,x,y,r,col,edge='none',lw=0):
        from matplotlib.patches import Circle
        self.ax.add_patch(Circle((x,y),r,fc=col,ec=edge,lw=lw*72/DPI,zorder=self.z()))

    def image(self,im,box):
        l,t,r,b=box
        return self.ax.imshow(im,extent=(l+.02,r-.02,b-.02,t+.02),interpolation='nearest',
                              aspect='auto',zorder=self.z())


    def save(self, stem):
        stem.parent.mkdir(parents=True, exist_ok=True)
        for fmt in ("png", "svg"):
            self.fig.savefig(stem.with_suffix("." + fmt), format=fmt, dpi=self.export_dpi,
                             facecolor="white", transparent=False)
