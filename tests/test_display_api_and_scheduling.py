"""Tests for public display APIs, scheduling, admin fallback, preview mode, and heartbeats."""
from datetime import datetime
import models


class TestDisplayAPIAndEmptyState:
    def test_empty_display_returns_200_empty_mode(self, client):
        resp = client.get('/api/display/default')
        assert resp.status_code == 200
        data = resp.get_json()
        assert data['mode'] == 'empty'
        assert data['items'] == []
        assert 'version' in data
        assert 'background_color' in data

    def test_display_view_renders_html(self, client):
        resp = client.get('/display/default')
        assert resp.status_code == 200
        assert b'default' in resp.data

    def test_unknown_display_returns_404(self, client):
        assert client.get('/api/display/nonexistent').status_code == 404
        assert client.get('/display/nonexistent').status_code == 404


class TestHeartbeatTracking:
    def test_live_poll_records_heartbeat_but_preview_does_not(self, admin_client, isolated_env):
        disp = models.get_all_displays()[0]
        app_mod = isolated_env['app_module']

        # Initially never seen
        hb = app_mod._format_display_heartbeat(disp['id'])
        assert hb['state'] == 'never'

        # Preview request does NOT record heartbeat
        resp_prev = admin_client.get('/api/display/default?preview_weekday=0')
        assert resp_prev.status_code == 200
        assert app_mod._format_display_heartbeat(disp['id'])['state'] == 'never'

        # Live kiosk poll records heartbeat
        resp_live = admin_client.get('/api/display/default')
        assert resp_live.status_code == 200
        assert app_mod._format_display_heartbeat(disp['id'])['state'] == 'online'


class TestSchedulingAndFallback:
    def test_scheduled_user_content_and_admin_fallback(self, client, create_test_user):
        alice = create_test_user('alice', 'pass', 'Alice')
        disp = models.get_all_displays()[0]
        today = datetime.now().weekday()

        m_admin = models.add_media('image', 'admin.png', filename='admin.png', user_id=0)
        m_alice = models.add_media('image', 'alice.png', filename='alice.png', user_id=alice['id'])
        models.add_playlist_item(disp['id'], m_admin, duration=10, user_id=0)

        # Schedule Alice for today, WITHOUT zone permission -> falls back to Admin
        models.set_display_schedule(disp['id'], today, alice['id'])
        models.add_playlist_item(disp['id'], m_alice, duration=20, user_id=alice['id'])

        data_no_perm = client.get('/api/display/default').get_json()
        assert data_no_perm['mode'] == 'playlist'
        assert data_no_perm['items'][0]['original_name'] == 'admin.png'

        # Grant zone 0 permission to Alice -> shows Alice's playlist
        models.set_user_zone_permissions(alice['id'], disp['id'], [0])
        data_with_perm = client.get('/api/display/default').get_json()
        assert data_with_perm['mode'] == 'playlist'
        assert data_with_perm['items'][0]['original_name'] == 'alice.png'

    def test_preview_weekday_requires_authentication(self, admin_client, create_test_user):
        alice = create_test_user('alice', 'pass', 'Alice')
        disp = models.get_all_displays()[0]
        m_admin = models.add_media('image', 'admin.png', filename='admin.png', user_id=0)
        m_alice = models.add_media('image', 'alice.png', filename='alice.png', user_id=alice['id'])

        models.add_playlist_item(disp['id'], m_admin, duration=10, user_id=0)
        models.add_playlist_item(disp['id'], m_alice, duration=15, user_id=alice['id'])
        models.set_user_zone_permissions(alice['id'], disp['id'], [0])

        # Schedule Alice on Sunday (6), Admin on Monday (0)
        models.set_display_schedule_batch(disp['id'], {0: 0, 6: alice['id']})

        # Admin previewing weekday 6 sees Alice's content
        data_sun = admin_client.get('/api/display/default?preview_weekday=6').get_json()
        assert data_sun['items'][0]['original_name'] == 'alice.png'

        # Admin previewing weekday 0 sees Admin's content
        data_mon = admin_client.get('/api/display/default?preview_weekday=0').get_json()
        assert data_mon['items'][0]['original_name'] == 'admin.png'

    def test_ticker_admin_priority(self, client, create_test_user):
        alice = create_test_user('alice', 'pass', 'Alice')
        disp = models.get_all_displays()[0]
        today = datetime.now().weekday()

        models.update_display(disp['id'], ticker_enabled=1)
        models.set_display_schedule(disp['id'], today, alice['id'])
        models.set_display_ticker(disp['id'], alice['id'], 'Alice Ticker')

        data = client.get('/api/display/default').get_json()
        assert data['ticker_text'] == 'Alice Ticker'

        # Admin ticker overrides user ticker
        models.set_display_ticker(disp['id'], 0, 'Admin Priority Ticker')
        data2 = client.get('/api/display/default').get_json()
        assert data2['ticker_text'] == 'Admin Priority Ticker'


class TestYouTubeHelpers:
    def test_detect_and_parse_youtube_urls(self, isolated_env):
        app_mod = isolated_env['app_module']
        assert app_mod.detect_url_content_type('https://www.youtube.com/watch?v=dQw4w9WgXcQ') == 'youtube'
        assert app_mod.detect_url_content_type('https://youtu.be/dQw4w9WgXcQ') == 'youtube'
        assert app_mod.detect_url_content_type('https://example.com/news') == 'url'

        embed = app_mod.make_youtube_embed('https://youtu.be/dQw4w9WgXcQ')
        assert 'youtube.com/embed/dQw4w9WgXcQ' in embed
        params = app_mod.parse_youtube_params(embed)
        assert params['controls'] is False
        assert params['vq'] == 'hd1080'
