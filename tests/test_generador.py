"""Public tests use synthetic data only; no Resolve installation or network."""
import json
import math
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest.mock import patch

import generador as g


def srt_text(points=None):
    points=points or [(0,0,10,20,1),(1.001,.001,12,22,3),(1.0011,.0011,14,25,4)]
    blocks=[]
    for i,(lon,lat,height,distance,speed) in enumerate(points):
        ms=i*533;end=ms+533
        def stamp(t):return f'00:00:{t//1000:02d},{t%1000:03d}'
        blocks.append(f'{i+1}\n{stamp(ms)} --> {stamp(end)}\n{{\\a2\\fs8}}F1.8 H:{height}m D:{distance}m HS:0.2m/s DS:{speed}m/s GPS:({lon},{lat}) ZOOM:1.00X')
    return '\n\n'.join(blocks)+'\n'


def atom(kind,data):return struct.pack('>I4s',len(data)+8,kind)+data


def make_mp4(path,frames=60,delta=4000,scale=120000,width=3840,height=2160):
    """Minimal ISO BMFF metadata fixture; not a playable movie."""
    mdhd=atom(b'mdhd',b'\0'*12+struct.pack('>II',scale,frames*delta)+b'\0'*4)
    hdlr=atom(b'hdlr',b'\0'*8+b'vide'+b'\0'*12)
    stts=atom(b'stts',b'\0'*4+struct.pack('>III',1,frames,delta))
    minf=atom(b'minf',atom(b'stbl',stts))
    tkhd=atom(b'tkhd',b'\0'*76+struct.pack('>II',width*65536,height*65536))
    Path(path).write_bytes(atom(b'ftyp',b'isom'+b'\0'*4)+atom(b'moov',atom(b'trak',tkhd+atom(b'mdia',mdhd+hdlr+minf))))


def balanced(text):
    level=0;quoted=False;escape=False
    for ch in text:
        if quoted:
            if escape:escape=False
            elif ch=='\\':escape=True
            elif ch=='"':quoted=False
        elif ch=='"':quoted=True
        elif ch=='{':level+=1
        elif ch=='}':
            level-=1
            if level<0:return False
    return level==0 and not quoted


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.home=patch.object(g,'HOME',self.root);self.home.start()
        self.srt=self.root/'Vuelo sintético.SRT';self.srt.write_text(srt_text(),encoding='utf-8-sig')
    def tearDown(self):
        self.home.stop();self.tmp.cleanup()
    def test_parse_bom_and_fields(self):
        rows,skipped=g.parse_srt(self.srt)
        self.assertEqual(len(rows),3);self.assertEqual(skipped,0)
        self.assertFalse(rows[0].valid);self.assertTrue(rows[1].valid)
        self.assertEqual(rows[1].ds,3);self.assertAlmostEqual(rows[1].t,.533)
        self.assertEqual(rows[1].lon,1.001);self.assertEqual(rows[1].lat,.001)
    def test_cp1252_and_crlf(self):
        text=srt_text().replace('\n','\r\n')+'\r\n# señal'
        self.srt.write_bytes(text.encode('cp1252'))
        self.assertEqual(len(g.parse_srt(self.srt)[0]),3)
    def test_common_subtitles_rejected(self):
        self.srt.write_text('1\n00:00:00,000 --> 00:00:01,000\nTexto sin telemetría',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'telemetría'):g.parse_srt(self.srt)
    def test_duplicate_times_rejected(self):
        self.srt.write_text(srt_text()+srt_text(),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'duplicados'):g.parse_srt(self.srt)
    def test_invalid_time_rejected(self):
        self.srt.write_text(srt_text().replace('00:00:00,533','00:00:00,000',1),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'inválida'):g.parse_srt(self.srt)
    def test_mp4_metadata(self):
        video=self.srt.with_suffix('.MP4');make_mp4(video)
        info=g.mp4_info(video)
        self.assertEqual(info['frames'],60);self.assertEqual(info['fps'],30)
        self.assertEqual((info['width'],info['height']),(3840,2160))
        self.assertEqual(g.video_for(self.srt),video)
    def test_nominal_potensic_frame_rate(self):
        video=self.root/'drift.mp4';make_mp4(video,frames=1437,delta=3998)
        info=g.mp4_info(video)
        self.assertEqual(info['fps'],30);self.assertEqual(info['sample_count'],1437)
        self.assertGreaterEqual(info['frames']/info['fps'],info['duration'])
    def test_generate_offline_and_references(self):
        video=self.srt.with_suffix('.MP4');make_mp4(video)
        with patch.object(g,'urlopen',side_effect=AssertionError('No network allowed')):
            manifest,_=g.generate([self.srt],self.root/'out')
        self.assertEqual(manifest[0]['frames'],60)
        for key in ('hud','map'):
            text=Path(manifest[0][key]).read_text(encoding='utf-8')
            self.assertTrue(balanced(text));self.assertIn('MediaOut1 = Saver',text)
            self.assertNotIn('Loader {',text)
            nodes=set(re.findall(r'(\w+) = (?:Background|Merge|Transform|TextPlus|RectangleMask|EllipseMask|PolylineMask|Custom|BezierSpline|Saver) \{',text))
            self.assertTrue(set(re.findall(r'SourceOp = "(\w+)"',text)) <= nodes)
            self.assertEqual(text.count('GlobalRange={0,59}'),1)
        self.assertTrue((self.root/'out'/'Importar_en_Resolve.lua').exists())
        self.assertEqual(len(json.loads((self.root/'out'/'manifest.json').read_text(encoding='utf-8'))),1)
    def test_without_video(self):
        manifest,_=g.generate([self.srt],self.root/'out',fps_override=25)
        self.assertIsNone(manifest[0]['video']);self.assertEqual(manifest[0]['fps'],25)
        self.assertEqual(manifest[0]['frames'],math.ceil(1.599*25))
    def test_override_cannot_accidentally_retime_video(self):
        make_mp4(self.srt.with_suffix('.MP4'))
        with self.assertRaisesRegex(ValueError,'desincronización'):
            g.generate([self.srt],self.root/'out',fps_override=25)
    def test_map_cache_offline(self):
        rows,_=g.parse_srt(self.srt);proj=g.Projection(rows,3840,2160)
        cache=self.root/'cache';cache.mkdir()
        data={'elements':[]}
        (cache/'synthetic.json').write_text(json.dumps({'bbox':[-1,0,1,2],'data':data}),encoding='utf-8')
        with patch.object(g,'urlopen',side_effect=AssertionError('No network allowed')):
            result,status=g.cartography(proj,online=False)
        self.assertEqual(result,data);self.assertIn('caché',status)
    def test_route_projection_and_no_gps(self):
        rows,_=g.parse_srt(self.srt);p=g.Projection(rows,3840,2160)
        for s in rows:
            if s.valid:
                x,y=p.xy(s.lon,s.lat);self.assertTrue(.72<x<.96);self.assertTrue(.10<y<.41)
        self.srt.write_text(srt_text([(0,0,10,20,1)]),encoding='utf-8')
        manifest,_=g.generate([self.srt],self.root/'out')
        self.assertIn('sin coordenadas',manifest[0]['map_status'])
    def test_multi_selection_and_unit_conversion(self):
        second=self.root/'Segundo.SRT';second.write_text(srt_text(),encoding='utf-8')
        manifest,_=g.generate([self.srt,second],self.root/'out',units='m/s')
        self.assertEqual(len(manifest),2)
        hud=Path(manifest[0]['hud']).read_text(encoding='utf-8')
        self.assertNotIn('NumberIn3*3.6',hud)
        importer=(self.root/'out'/'Importar_en_Resolve.lua').read_text(encoding='utf-8')
        self.assertIn('sourceFrames',importer)
        self.assertNotIn('DeleteTimeline',importer)
    def test_preview_is_renderable(self):
        rows,_=g.parse_srt(self.srt)
        info=dict(frames=48,fps=30,width=3840,height=2160,duration=1.599)
        im=g.preview(self.root/'preview.png',rows,info,g.Projection(rows,3840,2160),None,'km/h',.8)
        self.assertEqual(im.size,(1280,720));self.assertTrue((self.root/'preview.png').exists())


if __name__=='__main__':unittest.main()
