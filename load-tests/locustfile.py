# Run only against a disposable, isolated deployment, never a production database.
# One virtual user represents a room with three separate, real member tokens.
from locust import HttpUser, task, between
import random
class InvestigationRoom(HttpUser):
    wait_time=between(4,8)
    def on_start(self):
        self.tokens=[];self.code=None;self.task_id=None
        r=self.client.post('/api/rooms',json={'name':'负载听众'},name='create room')
        if r.status_code!=200:return
        room=r.json();self.code=room['code'];self.tokens.append(room['token'])
        for name in ('负载员工','负载记者'):
            r=self.client.post('/api/rooms/join',json={'code':self.code,'name':name},name='join room')
            if r.status_code!=200:return
            self.tokens.append(r.json()['token'])
        for token,role in zip(self.tokens,('listener','staff','reporter')):
            self.client.post(f'/api/rooms/{self.code}/role',headers=self.auth(token),json={'role':role},name='select role')
    def auth(self,token):return {'Authorization':'Bearer '+token}
    @task(4)
    def read_room_and_clues(self):
        if len(self.tokens)!=3:return
        token=random.choice(self.tokens)
        self.client.get(f'/api/rooms/{self.code}',headers=self.auth(token),name='room state')
        self.client.get(f'/api/rooms/{self.code}/clues',headers=self.auth(token),name='private clues')
    @task(5)
    def poll_board(self):
        if len(self.tokens)!=3:return
        self.client.get(f'/api/rooms/{self.code}/board',headers=self.auth(random.choice(self.tokens)),name='board poll')
    @task(1)
    def share(self):
        if len(self.tokens)!=3:return
        index=random.randrange(3);clue=('L1','E1','R1')[index]
        self.client.post(f'/api/rooms/{self.code}/share',headers=self.auth(self.tokens[index]),json={'clue_id':clue},name='share clue')
    @task(1)
    def discussion(self):
        if len(self.tokens)!=3:return
        self.client.post(f'/api/rooms/{self.code}/messages',headers=self.auth(random.choice(self.tokens)),json={'body':'核对公开记录。'},name='discussion')
    @task(1)
    def analysis(self):
        if len(self.tokens)!=3:return
        if self.task_id:
            r=self.client.get(f'/api/rooms/{self.code}/analysis/{self.task_id}',headers=self.auth(self.tokens[0]),name='analysis status')
            if r.ok and r.json()['status']=='succeeded':self.task_id=None
            return
        start=random.choice([0,1,2,3,4,5,6]);end=min(8,start+random.choice([1,2]))
        r=self.client.post(f'/api/rooms/{self.code}/analysis',headers=self.auth(self.tokens[0]),json={'start':start,'end':end,'method':random.choice(['mix','left','right','difference'])},name='submit analysis')
        if r.ok:self.task_id=r.json()['id']
