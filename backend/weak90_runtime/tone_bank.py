"""Phase-invariant, fixed-frequency binaural candidates (no truth required)."""
import numpy as np
from scipy import ndimage,signal

RATE=22050
FFT=2048
HOP=256
MIN_HZ=300.
MAX_HZ=4500.
LIMIT=100

def candidates(wave,rate=RATE,limit=LIMIT):
    """Return bounded candidate dicts plus truth-free numeric evidence.

    Each event is a fixed-frequency hypothesis over approximately 0.7 s.
    Phase coherence is magnitude-only and tolerates a constant interaural
    phase difference; real-world reverberation and moving sources remain hard.
    """
    wave=np.asarray(wave,dtype=float)
    if rate!=RATE or wave.ndim!=2 or wave.shape[1]!=2 or len(wave)<8*RATE:raise ValueError('Expected >=8 s stereo 22050 Hz audio')
    if limit!=LIMIT:raise ValueError('Fixed candidate limit')
    f,t,z=signal.stft(wave.T,rate,nperseg=FFT,noverlap=FFT-HOP,boundary=None,padded=False,axis=-1)
    band=(f>=MIN_HZ)&(f<=MAX_HZ);f=f[band];z=z[:,band,:]
    power=np.abs(z)**2;db=10.*np.log10(power+1e-14)
    frames=max(5,int(round(.70*rate/HOP)));frames+=1-frames%2
    core=ndimage.uniform_filter1d(db,size=frames,axis=-1,mode='nearest')
    shift=int(round(.80*rate/HOP))
    before=np.roll(core,shift,axis=-1);after=np.roll(core,-shift,axis=-1)
    excess=core-.5*(before+after)
    local=ndimage.uniform_filter1d(db,size=31,axis=1,mode='nearest')
    prominence=ndimage.uniform_filter1d(db-local,size=frames,axis=-1,mode='nearest')
    minexc=np.minimum(excess[0],excess[1]);minprom=np.minimum(prominence[0],prominence[1])
    proposal=minexc+.30*np.clip(minprom,-10,25)
    valid=(t>=.80+frames*HOP/(2*rate)) & (t<=float(t[-1])-.80-frames*HOP/(2*rate))
    proposal[:,~valid]=-1e6
    peaks=(proposal==ndimage.maximum_filter(proposal,size=(7,31),mode='nearest')) & (proposal>0)
    ids=np.flatnonzero(peaks);order=ids[np.argsort(proposal.ravel()[ids])[::-1]]
    cross=z[0]*np.conj(z[1]);cross_mean=(ndimage.uniform_filter1d(cross.real,size=frames,axis=-1,mode='nearest')+
                                         1j*ndimage.uniform_filter1d(cross.imag,size=frames,axis=-1,mode='nearest'))
    smoothpower=ndimage.uniform_filter1d(power,size=frames,axis=-1,mode='nearest')
    coherence=np.clip(np.abs(cross_mean)/(np.sqrt(smoothpower[0]*smoothpower[1])+1e-14),0,1)
    rows=[]
    for ix in order:
        fi,ti=np.unravel_index(int(ix),proposal.shape)
        freq=float(f[fi]);mid=float(t[ti])
        if any(abs(freq-r['frequency_hz'])<35. and abs(mid-r['mid'])<.35 for r in rows):continue
        st=max(0.,mid-.35);end=min(len(wave)/rate,mid+.35)
        ch=int(np.argmax(smoothpower[:,fi,ti]));times=np.linspace(st,end,61);freqs=np.full(len(times),freq)
        e=excess[:,fi,ti];p=prominence[:,fi,ti]
        vec=[float(proposal[fi,ti]),float(min(e)),float(max(e)),float(min(p)),float(max(p)),
             float(coherence[fi,ti]),float(abs(e[0]-e[1])),float(abs(p[0]-p[1])),
             float(.5*(before[0,fi,ti]+before[1,fi,ti])-.5*(after[0,fi,ti]+after[1,fi,ti])),
             float(freq/5000.)]
        rows.append(dict(channel=('left','right')[ch],start=st,end=end,mid=mid,frequency_hz=freq,
                         slope_hz_s=0.,score=float(proposal[fi,ti]),times=times,frequencies=freqs,
                         support_frames=len(times),features=vec))
        if len(rows)>=limit:break
    return rows

def matches(candidate,truth,max_hz=30.,min_overlap=.30):
    """Oracle-only training/diagnostic label, never called by inference."""
    return bool(abs(candidate['frequency_hz']-truth['frequency_hz'])<=max_hz and
                min(candidate['end'],truth['end'])-max(candidate['start'],truth['start'])>=min_overlap)
