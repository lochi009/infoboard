import json
import os

CONFIG_FILE = os.environ.get('INFOBOARD_CONFIG', 'config.json')


class Config:
    """Configuration management for the application."""

    def __init__(self, config_file=None):
        self._config_file = config_file
        self.config = self._load_config()

    def _load_config(self):
        """Load configuration from JSON file."""
        path = self._config_file or os.environ.get('INFOBOARD_CONFIG', CONFIG_FILE)
        if not os.path.exists(path):
            raise FileNotFoundError(
                f"{path} not found. Please create it from config.json.example"
            )

        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def get(self, key, default=None):
        """Get a configuration value."""
        return self.config.get(key, default)

    @property
    def admin_username(self):
        """Get admin username."""
        return self.config.get('admin_username', 'admin')

    @property
    def admin_password_hash(self):
        """Get admin password hash."""
        return self.config.get('admin_password_hash', '')

    @property
    def secret_key(self):
        """Get Flask secret key."""
        return self.config.get('secret_key', 'change-me-in-production')

    @property
    def port(self):
        """Get server port."""
        return self.config.get('port', 8080)

    @property
    def host(self):
        """Get server host."""
        return self.config.get('host', '0.0.0.0')

    @property
    def upload_folder(self):
        """Get upload folder path."""
        return self.config.get('upload_folder', 'uploads')

    @property
    def render_workers(self):
        """Max parallel workers for PDF rendering. Defaults to at most 2 cores to avoid RAM/swap spikes."""
        return self.config.get('render_workers', None)

    @property
    def render_format(self):
        """Image format for pre-rendered PDF pages ('jpeg' or 'png'). Defaults to 'jpeg' to save SD card writes."""
        fmt = str(self.config.get('render_format', 'jpeg') or 'jpeg').strip().lower()
        if fmt in ('jpg', 'jpeg'):
            return 'jpeg'
        if fmt == 'png':
            return 'png'
        return 'jpeg'

    @property
    def render_quality(self):
        """JPEG quality (50-98) for pre-rendered PDF pages when render_format is 'jpeg'."""
        try:
            q = int(self.config.get('render_quality', 88))
        except (TypeError, ValueError):
            q = 88
        return max(50, min(98, q))


# Global config instance
config = Config()
