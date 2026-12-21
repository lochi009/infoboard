"""Tests for authentication, role-based access control, and multi-user isolation."""
import models


class TestAuthentication:
    def test_admin_requires_login(self, client):
        resp = client.get('/admin', follow_redirects=False)
        assert resp.status_code == 302
        assert '/login' in resp.headers['Location']

    def test_admin_login_and_logout(self, client, isolated_env):
        resp = client.post('/login', data={
            'username': 'admin',
            'password': isolated_env['admin_password'],
        }, follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers['Location'].endswith('/admin')

        assert client.get('/admin').status_code == 200
        resp_out = client.get('/logout', follow_redirects=False)
        assert resp_out.status_code == 302
        assert client.get('/admin', follow_redirects=False).status_code == 302

    def test_failed_login_is_logged(self, client, isolated_env):
        resp = client.post('/login', data={'username': 'admin', 'password': 'wrong'})
        assert resp.status_code == 200
        buffered = isolated_env['app_module'].log_writer.get_buffered_entries()
        assert any(e['action'] == 'login_failed' and e['level'] == 'warning' for e in buffered)

    def test_standard_user_login(self, client, create_test_user):
        alice = create_test_user('alice', 'secret123', 'Alice')
        resp = client.post('/login', data={
            'username': alice['username'],
            'password': alice['password'],
        }, follow_redirects=False)
        assert resp.status_code == 302
        page = client.get('/admin')
        assert page.status_code == 200
        assert b'Meine Medienbibliothek' in page.data


class TestAdminOnlyEnforcement:
    def test_standard_user_blocked_from_admin_routes(self, client, create_test_user):
        alice = create_test_user('alice', 'secret123', 'Alice')
        client.post('/login', data={'username': alice['username'], 'password': alice['password']})
        disp = models.get_all_displays()[0]

        admin_routes = [
            ('POST', '/admin/display/create', {'name': 'Hack', 'width': '1920', 'height': '1080'}),
            ('POST', f'/admin/display/{disp["id"]}/settings', {'name': 'Hack'}),
            ('POST', f'/admin/display/{disp["id"]}/delete', {}),
            ('POST', '/admin/users/create', {'username': 'evil', 'password': 'x', 'display_name': 'Evil'}),
            ('GET', '/api/admin/logs', None),
            ('POST', '/admin/logs/clear', {}),
        ]
        for method, path, data in admin_routes:
            if method == 'GET':
                resp = client.get(path)
            else:
                resp = client.post(path, data=data, follow_redirects=False)
            assert resp.status_code in (302, 403), f'Expected 302/403 for {method} {path}, got {resp.status_code}'

        # Confirm none of the mutations took effect
        assert len(models.get_all_displays()) == 1
        assert models.get_user_by_username('evil') is None


class TestMultiUserMediaAndZoneIsolation:
    def test_user_cannot_modify_other_user_or_shared_media(self, client, create_test_user):
        alice = create_test_user('alice', 'secret123', 'Alice')
        bob = create_test_user('bob', 'secret123', 'Bob')

        m_bob = models.add_media('image', 'bob.png', filename='bob.png', user_id=bob['id'])
        m_shared = models.add_media('image', 'shared.png', filename='shared.png', user_id=-1)
        m_alice = models.add_media('image', 'alice.png', filename='alice.png', user_id=alice['id'])

        client.post('/login', data={'username': alice['username'], 'password': alice['password']})

        # Cannot rename or delete Bob's media
        client.post(f'/admin/rename/{m_bob}', data={'new_name': 'hacked'})
        assert models.get_media(m_bob)['original_name'] == 'bob.png'
        client.post(f'/admin/delete/{m_bob}')
        assert models.get_media(m_bob) is not None

        # Cannot rename or delete shared 'Alle' media (read-only for standard users)
        client.post(f'/admin/rename/{m_shared}', data={'new_name': 'hacked'})
        assert models.get_media(m_shared)['original_name'] == 'shared.png'
        client.post(f'/admin/delete/{m_shared}')
        assert models.get_media(m_shared) is not None

        # CAN preview shared 'Alle' media, CANNOT preview Bob's media
        assert client.get(f'/api/media/{m_shared}/preview').status_code == 200
        assert client.get(f'/api/media/{m_bob}/preview').status_code == 403

        # CAN rename own media
        resp = client.post(f'/admin/rename/{m_alice}', data={'new_name': 'alice_new.png'})
        assert resp.status_code in (200, 302)
        assert models.get_media(m_alice)['original_name'] == 'alice_new.png'

    def test_user_can_add_shared_media_to_permitted_playlist_only(self, client, create_test_user):
        alice = create_test_user('alice', 'secret123', 'Alice')
        bob = create_test_user('bob', 'secret123', 'Bob')
        disp = models.get_all_displays()[0]

        m_shared = models.add_media('image', 'shared.png', filename='shared.png', user_id=-1)
        m_bob = models.add_media('image', 'bob.png', filename='bob.png', user_id=bob['id'])

        client.post('/login', data={'username': alice['username'], 'password': alice['password']})

        # Without zone 0 permission -> 403
        resp = client.post(
            f'/admin/display/{disp["id"]}/playlist/add',
            data={'media_id': str(m_shared), 'duration': '10'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp.status_code == 403

        # Grant zone 0 permission
        models.set_user_zone_permissions(alice['id'], disp['id'], [0])

        # Can add shared media
        resp_ok = client.post(
            f'/admin/display/{disp["id"]}/playlist/add',
            data={'media_id': str(m_shared), 'duration': '15'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_ok.status_code == 200
        assert len(models.get_playlist_items(disp['id'], user_id=alice['id'])) == 1

        # Still cannot add Bob's media
        resp_bob = client.post(
            f'/admin/display/{disp["id"]}/playlist/add',
            data={'media_id': str(m_bob), 'duration': '15'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_bob.status_code in (403, 404)
        assert len(models.get_playlist_items(disp['id'], user_id=alice['id'])) == 1


class TestProxySandboxingAndSessionCookie:
    def test_session_cookie_samesite_is_lax(self, isolated_env):
        app = isolated_env['app_module'].app
        assert app.config.get('SESSION_COOKIE_SAMESITE') == 'Lax'

    def test_proxy_sandboxes_response_and_strips_upstream_headers(self, client, monkeypatch):
        target_url = 'https://example.org/signage'
        models.add_media('url', 'Signage', url=target_url, user_id=0)

        class _FakeResponse:
            status_code = 200
            headers = {
                'Content-Type': 'text/html; charset=utf-8',
                'X-Frame-Options': 'DENY',
                'Set-Cookie': 'evil=1; Path=/',
                'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'",
                'X-Custom-Leak': 'should-not-forward',
            }
            text = '<html><head><title>Hi</title></head><body>Hello</body></html>'
            content = text.encode('utf-8')

        import routes.public as public_routes
        monkeypatch.setattr(public_routes.http_requests, 'get', lambda *a, **kw: _FakeResponse())

        resp = client.get(f'/proxy?url={target_url}&scale=fit')
        assert resp.status_code == 200
        csp = resp.headers.get('Content-Security-Policy', '')
        assert csp == 'sandbox allow-scripts'
        assert 'allow-same-origin' not in csp
        assert 'Set-Cookie' not in resp.headers
        assert 'X-Frame-Options' not in resp.headers
        assert 'X-Custom-Leak' not in resp.headers
        body = resp.data.decode('utf-8')
        assert f'<base href="{target_url}">' in body
        assert 'scaleToFit' in body

    def test_proxy_rejects_unwhitelisted_url(self, client):
        resp = client.get('/proxy?url=https://evil.example/phish')
        assert resp.status_code == 403
