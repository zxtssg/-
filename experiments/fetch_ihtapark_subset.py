"""Fetch eight preselected, source-disjoint IHTApark clips by ZIP ranges."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import zipfile
import zlib
import fetch_satp_subset as remote

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'experiments'/'datasets'/'ihtapark'
remote.URL='https://zenodo.org/api/records/11184517/files/Binaural.zip/content'
remote.SIZE=1068732078

# Chosen by filename/date before audio feature extraction. All are the same
# park, but recorded on different days or seasons; they are not eight sites.
FILES=[
    ('20220202_Wed_12h00_Pos1_30sec.wav','50c8a4e9'),
    ('20220203_Thu_09h00_Pos2_30sec.wav','d5d3a944'),
    ('20220204_Fri_11h30_Pos3_30sec.wav','53720325'),
    ('20220205_Sat_08h30_Pos4_30sec.wav','40791439'),
    ('20220420_Wed_17h30_Pos1_30sec.wav','855cc553'),
    ('20220421_Thu_12h00_Pos2_30sec.wav','78a64e69'),
    ('20220429_Fri_18h00_Pos3_30sec.wav','7b4a1557'),
    ('20220501_Sun_09h00_Pos4_30sec.wav','a6b0f084'),
]


def fetch(pair):
    i,(name,expected_crc)=pair
    path=DEST/f'ihta_{i:02d}.wav'
    with zipfile.ZipFile(remote.RemoteZip()) as archive:
        info=archive.getinfo('Binaural/'+name)
        if format(info.CRC,'08x')!=expected_crc:raise ValueError('Unexpected archive member CRC: '+name)
        if path.is_file() and path.stat().st_size==info.file_size and format(zlib.crc32(path.read_bytes()),'08x')==expected_crc:
            data=path.read_bytes()
        else:
            data=archive.read(info)  # zipfile verifies the uncompressed CRC32.
            temp=path.with_suffix('.part');temp.write_bytes(data);temp.replace(path)
    result={'id':path.stem,'file':path.name,'upstream_name':name,'split':'new_holdout',
            'zip_crc32':expected_crc,'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
    print('VERIFIED',path.name,name,flush=True)
    return result


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:items=list(pool.map(fetch,enumerate(FILES,1)))
    result={'dataset':'Urban background sound recordings for virtual acoustics under various weather conditions at IHTApark',
            'authors':'Josep Llorca-Bofí, Jonas Heck, Christian Dreier, Michael Vorländer',
            'doi':'10.5281/zenodo.11184517','source':'https://zenodo.org/records/11184517',
            'license':'CC-BY-4.0','split':'new_holdout',
            'note':'All clips are from IHTApark, Aachen; do not count as independent geographic sites.',
            'files':items}
    (DEST/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('IHTAPARK_MANIFEST_OK files=',len(items),flush=True)


if __name__=='__main__':main()
