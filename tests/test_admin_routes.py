"""Integration tests for admin UI rendering, display/media/playlist/log routes."""
import io
from PIL import Image
import models


def _make_png_bytes():
    buf = io.BytesIO()
    Image.new('RGB', (16, 16), color=(255, 0, 0)).save(buf, format='PNG')
    buf.seek(0)
    return buf


class TestAdminPanelRendering:
    def test_admin_dashboard_renders_all_tabs(self, admin_client):
        resp = admin_client.get('/admin')
        assert resp.status_code == 200
        html = resp.data.decode('utf-8')
        assert 'id="tab-displays"' in html
        assert 'id="tab-content"' in html
        assert 'id="tab-users"' in html
        assert 'id="tab-logs"' in html
        assert 'id="playlist-picker-modal"' in html
        assert 'id="media-preview-modal"' in html
        assert 'static/css/admin.css' in html
        assert 'static/js/admin.js' in html
        assert 'window.INFOBOARD_ADMIN' in html

    def test_admin_static_assets_served(self, client):
        css = client.get('/static/css/admin.css')
        assert css.status_code == 200
        assert b'box-sizing' in css.data

        js = client.get('/static/js/admin.js')
        assert js.status_code == 200
        assert b'window.INFOBOARD_ADMIN' in js.data

    def test_confirm_dialogs_escape_quotes_without_script_injection(self, admin_client, create_test_user):
        payload = "O'Reilly \"Infoboard\" '); alert(1); //"
        # Create second display (so delete button renders), a user, and a media item with quotes
        admin_client.post('/admin/display/create', data={
            'name': payload,
            'slug': 'quote-display',
            'width': '1920',
            'height': '1080',
        })
        create_test_user('quoteuser', 'secret123', payload)
        models.add_media('image', payload, filename='quote.png', user_id=0)

        resp = admin_client.get('/admin')
        assert resp.status_code == 200
        html = resp.data.decode('utf-8')

        # No inline onsubmit="return confirm(...)" left in admin panel
        assert 'onsubmit="return confirm(' not in html
        # No broken confirmMediaDelete with raw JSON string in attribute
        assert 'confirmMediaDelete(' not in html or 'onsubmit="return confirmMediaDelete(this);"' in html
        assert 'data-confirm="Display &quot;O&#39;Reilly &#34;Infoboard&#34; &#39;); alert(1); //&quot; wirklich löschen?"' in html
        assert 'data-confirm="Benutzer &quot;O&#39;Reilly &#34;Infoboard&#34; &#39;); alert(1); //&quot; wirklich löschen?' in html
        assert 'data-media-name="O&#39;Reilly &#34;Infoboard&#34; &#39;); alert(1); //"' in html


class TestDisplayManagement:
    def test_create_update_layout_and_delete_display(self, admin_client):
        resp = admin_client.post('/admin/display/create', data={
            'name': 'Flur EG',
            'slug': 'flur-eg',
            'width': '1920',
            'height': '1080',
        }, follow_redirects=False)
        assert resp.status_code == 302

        displays = models.get_all_displays()
        new_disp = next(d for d in displays if d['name'] == 'Flur EG')

        # Switch layout to split-h
        resp_lay = admin_client.post(f'/admin/display/{new_disp["id"]}/layout', data={
            'layout_preset': 'split-h',
        }, follow_redirects=False)
        assert resp_lay.status_code == 302
        assert models.get_display(new_disp['id'])['layout_preset'] == 'split-h'
        assert len(models.get_zones_for_display(new_disp['id'])) == 2

        # Delete display
        resp_del = admin_client.post(f'/admin/display/{new_disp["id"]}/delete', follow_redirects=False)
        assert resp_del.status_code == 302
        assert models.get_display(new_disp['id']) is None


class TestMediaUploadAndPlaylists:
    def test_upload_image_and_manage_playlist(self, admin_client):
        resp = admin_client.post('/admin/upload', data={
            'file': (_make_png_bytes(), 'poster.png'),
        }, content_type='multipart/form-data', follow_redirects=False)
        assert resp.status_code == 302

        media_items = models.get_all_media()
        assert len(media_items) == 1
        media = media_items[0]
        assert media['content_type'] == 'image'
        assert media['original_name'] == 'poster.png'

        disp = models.get_all_displays()[0]
        # Add to playlist via AJAX
        resp_add = admin_client.post(
            f'/admin/display/{disp["id"]}/playlist/add',
            data={'media_id': str(media['id']), 'duration': '25'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_add.status_code == 200
        items = models.get_playlist_items(disp['id'], user_id=0)
        assert len(items) == 1
        assert items[0]['duration'] == 25

        # Update duration
        resp_dur = admin_client.post(
            f'/admin/display/{disp["id"]}/playlist/item/{items[0]["id"]}/duration',
            data={'duration': '40'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_dur.status_code == 200
        assert models.get_playlist_items(disp['id'], user_id=0)[0]['duration'] == 40

        # Remove item
        resp_rem = admin_client.post(
            f'/admin/display/{disp["id"]}/playlist/item/{items[0]["id"]}/remove',
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_rem.status_code == 200
        assert len(models.get_playlist_items(disp['id'], user_id=0)) == 0

    def test_add_url_media_and_owner_reassignment(self, admin_client):
        resp = admin_client.post('/admin/url', data={
            'url': 'https://example.org/info',
            'name': 'Infoseite',
        }, follow_redirects=False)
        assert resp.status_code == 302

        media = models.get_all_media()[0]
        assert media['content_type'] == 'url'

        # Reassign owner to shared 'Alle' (-1)
        resp_own = admin_client.post(
            f'/admin/media/{media["id"]}/owner',
            data={'user_id': '-1'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_own.status_code == 200
        assert models.get_media(media['id'])['user_id'] == -1


class TestAdminLogsAPI:
    def test_logs_endpoint_flush_and_clear(self, admin_client):
        resp = admin_client.get('/api/admin/logs')
        assert resp.status_code == 200
        data = resp.get_json()
        assert data['ok'] is True
        assert data['total'] >= 1  # login event

        resp_flush = admin_client.post(
            '/admin/logs/flush',
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_flush.status_code == 200
        assert resp_flush.get_json()['ok'] is True

        resp_clear = admin_client.post(
            '/admin/logs/clear',
            headers={'X-Requested-With': 'XMLHttpRequest'},
        )
        assert resp_clear.status_code == 200
        assert resp_clear.get_json()['ok'] is True
