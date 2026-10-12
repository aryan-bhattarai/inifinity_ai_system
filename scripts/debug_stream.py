import urllib.request
import json
import traceback

def run():
    try:
        # 1. Login
        req = urllib.request.Request(
            'http://localhost:8096/api/auth/login',
            data=json.dumps({'user_id': '0104', 'password': 'abc'}).encode('utf-8'),
            headers={'Content-Type': 'application/json'}
        )
        resp = urllib.request.urlopen(req)
        token = json.loads(resp.read().decode('utf-8'))['access_token']
        print("Got token")
        
        # 2. Stream
        req2 = urllib.request.Request(
            'http://localhost:8096/api/chat/stream',
            data=json.dumps({'message': 'hello'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'}
        )
        response = urllib.request.urlopen(req2)
        print("Response received, reading chunks...")
        while True:
            chunk = response.readline()
            if not chunk:
                break
            print(chunk.decode('utf-8').strip())
            
    except Exception as e:
        print(f"Error: {e}")
        if hasattr(e, 'read'):
            print(e.read().decode('utf-8'))

run()
