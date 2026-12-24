import requests

from nomm.gui.application import APP_NAME
from oauthlib.oauth2 import WebApplicationClient

def get_oauth_url() -> str:    
    redirect_uri = "nxm://oauth/callback"
    client_id= APP_NAME
    client = WebApplicationClient(client_id)

    authorization_uri = 'https://users.nexusmods.com/oauth/authorize?'

    url = client.prepare_request_uri(
        redirect_uri=authorization_uri,
        uri='nxm://oauth/callback',
        scope=[''],
        code_challenge_method='S256',
        code_challenge = codeChallenge,
        client_id = client_id,
        state=uuid()
    )

    return url

def fetch_access_token():
    client_id= APP_NAME
    client = WebApplicationClient(client_id)
    data = client.prepare_request_body(
        code='',
        redirect_uri='https://users.nexusmods.com/oauth/authorize?',
        client_id=client_id,
        client_secret= ''
    )
    token_url = 'https://users.nexusmods.com/oauth/token'
    response = requests.post(token_url, data=data)
