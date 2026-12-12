"""One descriptive figure for the existing -25 dB development replay; no trained fit."""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np

OUT = Path(__file__).resolve().parent/'adaptive_study/weak_path_audit_v1'


def main():
    summary=json.loads((OUT/'summary.json').read_text(encoding='utf8'))
    bins=[b for b in summary['local_snr_bins'] if b['n']]
    assert sum(b['n'] for b in bins)==432
    candidates=['Microsoft YaHei','SimHei','Noto Sans CJK SC','WenQuanYi Zen Hei']
    fonts={f.name for f in font_manager.fontManager.ttflist}
    font=next((f for f in candidates if f in fonts),None)
    if not font:
        raise RuntimeError('Install a supported Chinese sans-serif font to render the labels.')
    plt.rcParams.update({'font.family':font,'axes.unicode_minus':False,'svg.fonttype':'none',
                         'pdf.fonttype':42,'font.size':10})
    fig,ax=plt.subplots(figsize=(6.9,4.0))
    fig.subplots_adjust(left=.12,right=.97,bottom=.23,top=.78)
    fig.text(.12,.932,'同为全频带 −25 dB，局部信噪比越高，扫频越容易命中',fontsize=14,weight='bold')
    fig.text(.12,.85,'6 段城市录音上的 432 个合成扫频案例；标注为加路径后命中数 / 案例数。',
             fontsize=9,color='#46515A')
    x=np.arange(len(bins))
    for key,color,marker,label,ls in [('before','#4D575E','s','原系统','--'),('after','#006F80','o','加路径累积','-')]:
        y=[100*b[key]/b['n'] for b in bins]
        ax.plot(x,y,ls,marker=marker,color=color,markerfacecolor='white' if key=='before' else color,
                markersize=6,lw=1.8,label=label,clip_on=False)
    for i,b in enumerate(bins):
        y=100*b['after']/b['n']
        ax.annotate(f"{b['after']}/{b['n']}",(i,y),xytext=(0,9),textcoords='offset points',ha='center',
                    fontsize=9,color='#005766')
    lab=lambda b:(f"≥ {b['lo']:g}" if b['hi'] is None else f"[{b['lo']:g}, {b['hi']:g})").replace('-','−')
    ax.set(xticks=x,xticklabels=[lab(b) for b in bins],ylim=(0,101),xlim=(-.18,len(x)-.78),
           yticks=[0,25,50,75,100],xlabel='真实扫频轨迹附近的局部信噪比（dB）',ylabel='严格命中率（%）')
    ax.legend(loc='upper left',frameon=False,fontsize=9)
    ax.grid(axis='y',color='#DCE1E4',lw=.7)
    ax.set_axisbelow(True)
    for name in ('top','right'):
        ax.spines[name].set_visible(False)
    ax.tick_params(length=3,color='#798188')
    fig.text(.12,.043,'仅展示有样本的分箱；同一录音的窗口和增益版本不是独立录音。',fontsize=8,color='#55616B')
    fig.savefig(OUT/'local_snr.svg')
    fig.savefig(OUT/'local_snr.png',dpi=180)
    plt.close(fig)


if __name__=='__main__':
    main()
