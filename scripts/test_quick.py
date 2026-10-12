import urllib.request
import json

try:
    req = urllib.request.Request(
        'http://localhost:8090/api/auth/login',
        data=json.dumps({'user_id': '0104', 'password': 'abc'}).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    resp = urllib.request.urlopen(req)
    token = json.loads(resp.read().decode('utf-8'))['access_token']
    
    req2 = urllib.request.Request(
        'http://localhost:8090/api/chat/quick',
        data=json.dumps({'question_id': 'q1'}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'}
    )
    resp2 = urllib.request.urlopen(req2)
    print(json.loads(resp2.read().decode('utf-8'))['response'])
except Exception as e:
    print(e)
