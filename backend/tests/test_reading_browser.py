"""M14：仅在隔离 MySQL 环境使用合成资料进行多视口走查。"""
import os
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import ForumGroup, Resource, ResourceNote, ResourceExternal
from app.models.resources import ResourceFavorite
from tests.test_governance_browser import run_browser


@pytest.mark.skipif(os.getenv('RUN_BROWSER') != '1', reason='需要本地 Chrome 及隔离测试库')
def test_reading_journey(db, seeded, tmp_path):
    directory = Path(os.getenv('M14_SHOTS') or tmp_path)
    directory.mkdir(parents=True, exist_ok=True)
    db.add_all([
        ForumGroup(id='lab-group', name='电路研习组', creator_id='u_teacher', rules='["课前预习"]'),
        Resource(id='lab', title='节点电压法：从电路图到方程组', author_id='u_teacher',
                 summary='先选参考点，再列出每个节点的电流方程。', status='published',
                 ft_search_text='节点电压法 电路图', resource_type='platform_note'),
        Resource(id='course', title='模拟电路实验手册', author_id='u_teacher',
                 summary='实验板接线、仪器使用和常见读数问题。', status='published',
                 source_note='电路实验室', resource_type='external_resource'),
        Resource(id='long', title='实验记录：' + 'ADC0123456789' * 16,
                 author_id='u_teacher', status='published', resource_type='platform_note'),
    ])
    # 同一秒写入，分页必须有稳定的次级排序。
    for n in range(55):
        db.add(Resource(id=f'draft-{n:02}', title=f'草稿 {n:02}', author_id='u_student',
                        status='draft', resource_type='platform_note', updated_at=datetime(2026, 1, 1)))
    db.flush()
    db.add_all([ResourceNote(resource_id='lab', body='选择参考节点。\n' + '核对每条支路的电流方向。\n' * 65),
                ResourceNote(resource_id='long', body='测量值：' + 'abcdef' * 120),
                ResourceExternal(resource_id='course', url='https://example.test/guide')])
    db.commit()
    run_browser('verify-reading.mjs', seeded, str(directory))
    db.expire_all()
    assert db.scalar(select(ResourceFavorite.resource_id).where(
        ResourceFavorite.user_id == 'u_student')) == 'lab'
    assert db.get(ForumGroup, 'lab-group').rules == '["附上实验记录"]'
    notice = db.scalars(select(Resource).where(Resource.title == '实验室开放时间')).one()
    assert notice.status == 'draft' and notice.notice.body == '周三下午开放。'
