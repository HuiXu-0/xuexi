"""M13：真正的请求隔离、提交后回读和异常回滚，使用隔离 MySQL。"""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1 import admin_views, teacher_views
from app.services import group_service
from app.core.config import get_settings
from app.main import app
from app.models import (ForumGroup, ForumGroupMember, ForumJoinRequest, ForumPost,
                        ModerationCase, ModerationRule, Resource, ResourceNote, Tag)
from app.services import agent_llm


def login(api, seeded, role):
    res = api.post('/api/auth/login', json={'account': role, 'password': seeded['password']})
    assert res.status_code == 200, res.text
    return {'Authorization': 'Bearer ' + res.json()['access_token']}


def test_controlled_access_revocation_and_demo_exclusion(db, seeded, monkeypatch):
    with TestClient(app) as api:
        form = {'email': 'new@example.org', 'password': 'TestPass1234',
                'agreement': True, 'display_name': '试点学生'}
        registered = api.post('/api/auth/register', json=form)
        assert registered.status_code == 201, registered.text
        uid = registered.json()['user_id']
        headers = {'Authorization': 'Bearer ' + registered.json()['access_token']}
        demo = login(api, seeded, 'student')
        settings = get_settings()
        monkeypatch.setattr(settings, 'app_env', 'staging')
        monkeypatch.setattr(settings, 'campus_user_ids', 'u_student')
        assert api.post('/api/auth/register', json={**form, 'email': 'unverified@example.org'}).status_code == 403
        assert api.get('/api/auth/me', headers=demo).status_code == 401
        assert api.post('/api/auth/login', json={'account': 'student', 'password': seeded['password']}).status_code == 403
        assert api.get('/api/learning/profile', headers=headers).status_code == 401
        monkeypatch.setattr(settings, 'campus_user_ids', uid)
        assert api.get('/api/learning/profile', headers=headers).status_code == 200
        assert api.post('/api/forum/posts', headers=headers, json={
            'title': '暂缓讨论', 'body': '正文', 'kind': 'discussion'}).status_code == 403
        monkeypatch.setattr(settings, 'campus_user_ids', '')
        assert api.get('/api/learning/profile', headers=headers).status_code == 401


def test_concurrent_retry_snapshot_and_withdrawal(db, seeded, monkeypatch):
    started, resume = Event(), Event()

    def analyze(*args, **kwargs):
        started.set()
        resume.wait(10)
        return {'recommendation': 'review'}

    monkeypatch.setattr(agent_llm, 'analyze_content', analyze)
    with TestClient(app) as api, ThreadPoolExecutor(max_workers=1) as pool:
        student, admin = login(api, seeded, 'student'), login(api, seeded, 'admin')
        created = api.post('/api/resources', headers=student, json={
            'resource_type': 'platform_note', 'title': '电路笔记', 'body': '真实正文',
        })
        rid = created.json()['resource_id']
        check = {'content_type': 'platform_note', 'content_id': rid,
                 'content_version': 1, 'snapshot': {'body': '客户端错误快照'}}
        url = '/api/moderation/check'
        first = pool.submit(api.post, url, headers=student, json=check)
        try:
            assert started.wait(8)
            retry = api.post(url, headers=student, json=check)
        finally:
            resume.set()
        case_id = first.result().json()['data']['case_id']
        assert retry.json()['data']['case_id'] == case_id
        case = db.scalars(select(ModerationCase).where(ModerationCase.content_id == rid)).one()
        assert json.loads(case.snapshot)['body'] == '真实正文'
        db.rollback()
        review = f'/api/moderation/cases/{case_id}/review'
        assert api.post(review, headers=admin, json={'action': 'approve'}).status_code == 200
        assert api.post(f'/api/resources/{rid}/withdraw', headers=student).status_code == 200
        assert api.post(review, headers=admin, json={'action': 'restore'}).status_code == 409
        assert api.post(url, headers=student, json=check).status_code == 409
        assert db.get(Resource, rid).status == 'hidden'
        assert db.get(ResourceNote, rid).body == '真实正文'


def test_profile_partial_update_and_stale_write(db, seeded):
    with TestClient(app) as api:
        student = login(api, seeded, 'student')
        url = '/api/learning/profile'
        first = api.put(url, headers=student, json={'base_version': 0,
            'basics': {'grade': '大三', 'bio': '简介'}, 'preferences': {'weekly_minutes': 90}})
        assert first.status_code == 200
        update = {'base_version': 1, 'basics': {'bio': ''}}
        assert api.put(url, headers=student, json=update).status_code == 200
        assert api.put(url, headers=student, json={**update, 'display_name': '过期修改'}).status_code == 409
        after = api.get(url, headers=student).json()
        assert after['basics'] == {'grade': '大三', 'bio': ''}
        assert after['preferences']['weekly_minutes'] == 90
        assert after['display_name'] == 'student'


def fail_audit(*args, **kwargs):
    raise HTTPException(503, '测试审计写入失败')


def test_group_isolation_approval_rollback_and_leave(db, seeded, monkeypatch):
    db.add_all([ForumGroup(id='lab', creator_id='u_teacher', name='实验课'),
                ForumGroup(id='other', creator_id='u_admin', name='其他组', visibility='members')])
    db.flush()
    db.add_all([ForumPost(id=gid, title='教学讨论', group_id=gid) for gid in ('lab', 'other')])
    db.commit()
    with TestClient(app) as api:
        student, teacher = login(api, seeded, 'student'), login(api, seeded, 'teacher')
        base = '/api/forum/groups/lab'
        assert api.get('/api/forum/posts').json()['total'] == 0
        for headers in (student, teacher):
            assert api.get('/api/forum/posts', headers=headers).json()['total'] == 1
            assert api.get('/api/forum/posts?group_id=other', headers=headers).json()['total'] == 0
        assert api.get('/api/teacher/groups/other/requests', headers=teacher).status_code == 403
        assert api.post(base + '/notices', headers=teacher, json={'title': '组内公告'}).status_code == 201
        assert api.get(base + '/notices', headers=student).status_code == 403
        rid = api.post(base + '/members', headers=student, json={}).json()['request_id']
        path = f'/api/teacher/groups/lab/requests/{rid}/handle'
        with monkeypatch.context() as patch:
            # 审批事务已抽到 group_service：审计与业务同事务提交
            patch.setattr(group_service, 'build_audit_event', fail_audit)
            assert api.post(path, headers=teacher, json={'approved': True}).status_code == 503
        assert db.get(ForumJoinRequest, rid).status == 'pending'
        assert db.get(ForumGroup, 'lab').member_count == 0
        assert db.get(ForumGroupMember, 'lab:u_student') is None
        db.rollback()
        assert api.post(path, headers=teacher, json={'approved': True}).status_code == 200
        assert api.post(path, headers=teacher, json={'approved': True}).status_code == 409
        assert api.get(base + '/notices', headers=student).json()['items'][0]['title'] == '组内公告'
        assert api.delete(base + '/members/me', headers=student).status_code == 200
        assert api.get(base + '/notices', headers=student).status_code == 403
        assert api.get('/api/forum/groups', headers=student).json()['items'][0]['notices'] == []
        assert db.get(ForumGroup, 'lab').member_count == 0
        assert db.get(ForumGroupMember, 'lab:u_student') is None


def test_rule_rollback_and_disabled_tag_target(db, seeded, monkeypatch):
    db.add_all([ModerationRule(id='length', name='长度', rule_type='deterministic', body='limit = 20000'),
                Tag(id='a', name='原标签'), Tag(id='b', name='停用标签', status='disabled')])
    db.commit()
    with TestClient(app) as api:
        admin = login(api, seeded, 'admin')
        result = api.patch('/api/admin/taxonomy/tag/a', headers=admin, json={
            'status': 'disabled', 'target_id': 'b', 'reason': '验证目标状态'})
        assert result.status_code == 422
        monkeypatch.setattr(admin_views, 'record_audit', fail_audit)
        result = api.patch('/api/admin/rules/length', headers=admin, json={
            'body': 'limit = 10000', 'reason': '验证原子提交'})
        assert result.status_code == 503
        assert db.get(ModerationRule, 'length').body == 'limit = 20000'
        assert db.get(Tag, 'a').status == 'active'


def test_distinct_teacher_queues_and_actions(db, seeded):
    from app.models.teacher_ops import ResourceCaseAuthorization, TeacherQuestion
    from app.models.users import User, UserRole

    db.add(User(id='u_second', display_name='second', email='second@example.org',
                password_hash=db.get(User, 'u_teacher').password_hash, status='active'))
    db.flush()
    db.add(UserRole(user_id='u_second', role_id='role_teacher'))
    for key in ('teacher', 'second'):
        uid = 'u_' + key
        db.add(ForumGroup(id=key, creator_id=uid, name=key, visibility='members'))
        db.add(Resource(id=key, title=key, author_id='u_student', resource_type='project_case'))
        db.flush()
        db.add(TeacherQuestion(id=key, group_id=key, kind='提问', title=key, body='仅限本组', status='pending'))
        db.add(ResourceCaseAuthorization(id=key, requested_by=uid, case_id=key,
            case_title=key, student_id='u_student', sections='{}', state='pending'))
    db.commit()
    with TestClient(app) as api:
        for key, other in [('teacher', 'second'), ('second', 'teacher')]:
            headers = login(api, seeded, key)
            for route in ['groups', 'questions', 'authorizations']:
                data = api.get('/api/teacher/' + route, headers=headers).json()
                assert data['total'] == 1 and data['items'][0]['id'] == key
            data = api.get('/api/teacher/overview', headers=headers).json()
            assert data['pending_authorizations'] == data['open_questions'] == 1
            assert api.post(f'/api/teacher/questions/{other}/reply', headers=headers,
                            json={'reply': '不属于我的组'}).status_code == 404
            assert api.post(f'/api/teacher/authorizations/{other}/remind', headers=headers,
                            json={'note': '不属于我的推荐'}).status_code == 404
            assert api.get(f'/api/case-authorizations/case/{other}', headers=headers).status_code == 404
            assert api.get(f'/api/forum/groups/{other}/notices', headers=headers).status_code == 403


def test_model_return_after_edit_does_not_publish(db, seeded, monkeypatch):
    started, resume = Event(), Event()

    def analyze(*args, **kwargs):
        started.set()
        resume.wait(10)
        return {'recommendation': 'allow'}

    monkeypatch.setattr(agent_llm, 'analyze_content', analyze)
    with TestClient(app) as api, ThreadPoolExecutor(max_workers=1) as pool:
        student = login(api, seeded, 'student')
        created = api.post('/api/resources', headers=student, json={
            'resource_type': 'platform_note', 'title': '初稿', 'body': '第一页',
        })
        rid = created.json()['resource_id']
        pending = pool.submit(api.post, '/api/moderation/check', headers=student,
                              json={'content_type': 'platform_note', 'content_id': rid})
        try:
            assert started.wait(8)
            edit = {'title': '新版本', 'body': '第二页', 'base_version': 1}
            assert api.patch(f'/api/resources/{rid}/note', headers=student, json=edit).status_code == 200
            assert api.patch(f'/api/resources/{rid}/note', headers=student, json=edit).status_code == 409
        finally:
            resume.set()
        assert pending.result().status_code == 409
        assert db.get(Resource, rid).version == 2
        assert db.get(Resource, rid).status == 'draft'
        assert db.get(ResourceNote, rid).body == '第二页'
        assert db.scalar(select(ModerationCase.status).where(ModerationCase.content_id == rid)) == 'closed'


def test_account_action_rollback_on_audit_failure(db, seeded, monkeypatch):
    from app.models.users import UserRole
    from app.services import audit_service

    with TestClient(app) as api:
        admin = login(api, seeded, 'admin')
        monkeypatch.setattr(audit_service, 'record_audit', fail_audit)
        res = api.post('/api/admin/accounts/u_student/action', headers=admin, json={
            'action': 'assign', 'role_code': 'teacher', 'reason': '验证回滚'})
        assert res.status_code == 503
        assert db.scalar(select(UserRole).where(
            UserRole.user_id == 'u_student', UserRole.role_id == 'role_teacher')) is None
