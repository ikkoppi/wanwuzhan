import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import export_resources as export


class ExportTest(unittest.TestCase):
    def test_description_removes_ads_and_rejects_title_only(self):
        self.assertEqual(export.description('教程', '名称：教程\n标签：#学习\n📢关注我们的官方频道获取更多内容'), '')
        self.assertEqual(export.description('教程', '简介：适合有基础的读者练习构图与镜头语言。\n链接：https://example.org'), '适合有基础的读者练习构图与镜头语言。')

    def test_export_and_approval_use_the_same_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / 'resources.db'
            runtime = root / 'runtime'
            baseline = runtime / 'publish'
            image = io.BytesIO()
            Image.new('RGB', (100, 100)).save(image, 'PNG')
            intro = '适合有基础的读者练习构图与镜头语言。'
            time = '2026-05-01T16:30:00+00:00'
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.executescript('''
                    CREATE TABLE resources(resource_id,title,content,created_at,updated_at);
                    CREATE TABLE resource_image_selection(resource_id,url,kind);
                    CREATE TABLE resource_external_assets(resource_id,value,asset_kind,position);
                    CREATE TABLE resource_assets(resource_id,uri,content_hash,media_type,created_at);
                    CREATE TABLE resource_link_details(resource_id,platform,payload_json);
                    CREATE TABLE resource_field_values(resource_id,field_key,value_json);
                ''')
                for key in ('good', 'other', 'badimage', 'pending', 'noinfo'):
                    rid = 'collection:good' if key == 'good' else f'resource_{key}'
                    conn.execute('INSERT INTO resources VALUES(?,?,?,?,?)', (rid, '练习', intro if key not in ('noinfo','pending') else '', time, time))
                    if key != 'pending':
                        conn.execute('INSERT INTO resource_image_selection VALUES(?,?,?)', (rid, key, 'collection'))
                    conn.execute('INSERT INTO resource_link_details VALUES(?,?,?)', (rid, 'quark', json.dumps({'transfer_status': '待处理' if key == 'pending' else '已完成', 'transferred_url': 'https://pan.quark.cn/s/test'})))
                conn.execute('INSERT INTO resource_link_details VALUES(?,?,?)', ('collection:good', 'baidu', json.dumps({'transfer_status': '已完成', 'transferred_url': 'https://pan.baidu.com/s/test'})))
            before = db.read_bytes()
            with patch.object(export, 'picture_bytes', side_effect=lambda source, _: (image.getvalue() if source in ('good', 'other') else b'broken', False)):
                report = export.export(db, runtime, baseline)
            self.assertEqual(db.read_bytes(), before)
            self.assertEqual(report['candidates'], 2)
            by_id = {item['id']: item for item in report['records']}
            self.assertCountEqual(by_id['resource_pending']['reasons'], ['缺简介', '缺已完成转存链接', '缺图'])
            self.assertEqual(by_id['resource_badimage']['reasons'], ['图片不可用'])
            entry = next(item for item in export.read_index(runtime / 'candidate') if item['id'] == 'collection:good')
            self.assertEqual(entry['added'], '2026-05-02')
            self.assertEqual(len(entry['links']), 2)
            self.assertNotIn('description', entry)
            approval = runtime / 'approval.json'
            export.write_json(approval, {'approved': {entry['id']: by_id[entry['id']]['review_digest']}})
            self.assertEqual(export.promote(runtime, approval, baseline), 1)
            self.assertEqual(export.read_index(baseline), [entry])
            export.write_json(runtime / 'candidate/details/collection~good.json', {'description': 'changed'})
            with self.assertRaisesRegex(ValueError, '与已核对的版本不同'):
                export.promote(runtime, approval, baseline)
            self.assertEqual(export.read_index(baseline), [entry])
            with patch.object(export, 'picture_bytes', side_effect=lambda source, _: (image.getvalue(), False) if source == 'other' else (None, True)):
                report = export.export(db, runtime, baseline)
            self.assertEqual(report['delta']['removed'], ['collection:good'])
            other = next(item for item in report['records'] if item['id'] == 'resource_other')
            export.write_json(approval, {'approved': {'resource_other': other['review_digest']}})
            with self.assertRaisesRegex(ValueError, '图片暂不可核验'):
                export.promote(runtime, approval, baseline)
            self.assertEqual(export.read_index(baseline), [entry])

    def test_static_pagination_detail_and_sitemap(self):
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory) / 'site'
            export.create_site(site, '资源目录')
            entries = []
            for index in range(13):
                rid = f'collection:{index:02}'
                entries.append({'id': rid, 'title': '摄影 & 构图', 'category': '学习', 'summary': '曝光练习',
                                'cover': 'assets/hero.webp', 'added': '2026-05-02', 'updated': '2026-05-02',
                                'tags': ['摄影', '构图'], 'links': [{'provider': '夸克网盘', 'url': 'https://pan.quark.cn/s/test'}]})
                export.write_json(site / 'details' / f'{export.file_key(rid)}.json', {'description': '详细简介', 'specs': ['全 DLC']})
            export.render_pages(site, entries, preview=False)
            home = (site / 'index.html').read_text(encoding='utf-8')
            second = (site / 'page/2/index.html').read_text(encoding='utf-8')
            detail = (site / 'resources/collection~00/index.html').read_text(encoding='utf-8')
            self.assertEqual(home.split('<template', 1)[0].count('<article class="card">'), 12)
            self.assertEqual(second.split('<template', 1)[0].count('<article class="card">'), 1)
            self.assertIn('page/2/#recent', home)
            self.assertIn('https://wanwuzhan.com/page/2/', second)
            self.assertIn('摄影 &amp; 构图', detail)
            self.assertIn('详细简介', detail)
            self.assertIn('全 DLC', detail)
            self.assertIn('catalog?tag=', detail)
            self.assertEqual((site / 'sitemap.xml').read_text(encoding='utf-8').count('<loc>'), 14)


if __name__ == '__main__':
    unittest.main()
