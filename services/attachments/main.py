from common.app import create_app
from common.config import Settings

app = create_app(Settings(service_name="attachments"))
