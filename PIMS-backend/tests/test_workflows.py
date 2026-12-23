"""Exercise HTTP routes against a disposable local PostgreSQL database."""
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest import TestCase
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import psycopg
from fastapi.testclient import TestClient

DSN = os.environ["PHX_TEST_DSN"]
target = urlsplit(DSN)
if target.hostname != "127.0.0.1" or target.path != "/phx_performance_test":
    raise RuntimeError("Use a disposable localhost database named phx_performance_test")
os.environ["DATABASE_URL"] = DSN
os.environ["SUPABASE_URL"] = "https://example.invalid"

from app.auth import get_current_user
from app.main import app


class Workflows(TestCase):
    @classmethod
    def setUpClass(cls):
        # The caller creates an empty, disposable database first.
        with psycopg.connect(DSN) as db:
            db.execute(Path(__file__).with_name("schema.sql").read_text())
            for role in ('authenticated', 'anon'):
                if not db.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (role,)).fetchone():
                    db.execute(f'CREATE ROLE {role} NOLOGIN')
            db.execute("GRANT USAGE ON SCHEMA public TO authenticated")
            db.execute("GRANT SELECT ON assets, kits, teams TO authenticated")
            db.execute("""
                ALTER TABLE assets ENABLE ROW LEVEL SECURITY;
                ALTER TABLE kits ENABLE ROW LEVEL SECURITY;
                ALTER TABLE teams ENABLE ROW LEVEL SECURITY;
                CREATE POLICY assets_visible ON assets FOR SELECT TO authenticated USING (true);
                CREATE POLICY active_kits ON kits FOR SELECT TO authenticated USING (active);
                CREATE POLICY active_teams ON teams FOR SELECT TO authenticated USING (active);
            """)
            db.execute((Path(__file__).parents[1] / "migrations" /
                        "20261216_dashboard_inventory_summary.sql").read_text())
            db.execute((Path(__file__).parents[1] / "migrations" /
                        "20261218_request_history_archive.sql").read_text())
            db.execute((Path(__file__).parents[1] / "migrations" /
                        "20261219_request_pickup_not_taken.sql").read_text())
            db.execute((Path(__file__).parents[1] / "migrations" /
                        "20261221_request_submission_id.sql").read_text())
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def setUp(self):
        self.roles = {}
        self.team, self.kit, self.general, self.empty = [uuid4() for _ in range(4)]
        with psycopg.connect(DSN) as db:
            db.execute("TRUNCATE asset_movements, request_items, requests, assets, kits, people, teams")
            db.execute("INSERT INTO teams(team_id,team_code,team_name) VALUES (%s,'PHX','Fixtures')", (self.team,))
            for name, role in [('user','USER'), ('other','USER'), ('manager','MANAGER'),
                               ('second','MANAGER'), ('admin','ADMIN'), ('developer','DEVELOPER')]:
                person, auth_id = uuid4(), uuid4()
                db.execute("""INSERT INTO people(person_id,auth_user_id,first_name,last_name,email,team_id,system_role)
                              VALUES (%s,%s,%s,'Fixture',%s,%s,%s)""", (person,auth_id,name,name+'@example.invalid',self.team,role))
                self.roles[name] = {"person_id": str(person), "system_role": role, "auth_id": str(auth_id)}
            db.execute("""INSERT INTO kits(kit_id,kit_code,kit_name,team_id,assigned_person_id,is_general)
                          VALUES (%s,'K','Assigned',%s,%s,false),(%s,'G','General',%s,NULL,true),
                                 (%s,'E','Empty',%s,NULL,false)""",
                       (self.kit,self.team,self.roles['manager']['person_id'],self.general,self.team,self.empty,self.team))
            self.assets = [str(uuid4()) for _ in range(5)]
            for j, asset in enumerate(self.assets):
                steward = self.roles['second' if j == 1 else 'manager']['person_id'] if j != 3 else None
                db.execute("""INSERT INTO assets(asset_id,asset_code,name,asset_type,team_id,kit_id,responsible_person_id,current_possession_id)
                              VALUES (%s,%s,'Fixture camera','Camera',%s,%s,%s,%s)""",
                           (asset, f'A{j}', self.team, self.general if j == 3 else self.kit, steward, steward))

    def call(self, path, actor='user', payload=None, expected=200):
        # Per-call override is used only for sequential tests. Concurrent tests call
        # route functions with their explicit actor dictionaries.
        app.dependency_overrides[get_current_user] = lambda: self.roles[actor]
        try:
            response = (self.client.get('/api'+path) if payload is None
                        else self.client.post('/api'+path,json=payload))
        finally:
            app.dependency_overrides.clear()
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def request(self, assets, actor='user', kit=None):
        return self.call('/requests', actor, {'asset_ids': assets, 'requested_kit_id': str(kit) if kit else None}, 201)

    def finish(self, request, items, actor='admin', selected=None, expected=200):
        if selected is None:
            selected = items
        return self.call(f'/requests/{request}/items/finish', actor,
                         {'decision':'APPROVED','request_item_id':selected,'finish_scope':items}, expected)

    def test_finish_pickup_closes_unselected_items_without_moving_them(self):
        asset_ids = self.assets[:2]
        request = self.request(asset_ids)
        request_id = request['request_id']
        item_ids = [item['request_item_id'] for item in request['items']]
        self.finish(request_id, item_ids)
        route = f'/requests/{request_id}/checkout/finish'
        self.call(route, payload={'asset_ids': asset_ids[:1], 'pickup_scope': asset_ids[:1]}, expected=409)
        self.call(route, 'other', {'asset_ids': asset_ids[:1], 'pickup_scope': asset_ids}, expected=403)
        with psycopg.connect(DSN) as db:
            original = db.execute("SELECT status, current_possession_id, kit_id FROM assets WHERE asset_id=%s", (asset_ids[1],)).fetchone()
        result = self.call(route, payload={'asset_ids': asset_ids[:1], 'pickup_scope': asset_ids})
        self.assertEqual(result['status'], 'CHECKED_OUT')
        self.assertEqual(result['not_taken_asset_ids'], asset_ids[1:])
        self.call(route, payload={'asset_ids': asset_ids[:1], 'pickup_scope': asset_ids}, expected=409)
        with psycopg.connect(DSN) as db:
            self.assertEqual(db.execute("SELECT status, current_possession_id, kit_id FROM assets WHERE asset_id=%s", (asset_ids[1],)).fetchone(), original)
            self.assertEqual(db.execute("SELECT count(*) FROM asset_movements WHERE asset_id=%s", (asset_ids[1],)).fetchone()[0], 0)

        item_statuses = {
            item['asset_id']: item['item_status']
            for item in self.call('/requests/history')['items'][0]['items']
        }
        self.assertEqual(item_statuses, {asset_ids[0]: 'TAKEN', asset_ids[1]: 'NOT_TAKEN'})
        self.call('/requests/pickup-outcomes', expected=403)
        self.assertEqual(self.call('/requests/pickup-outcomes', 'manager')[0]['asset_code'], 'A1')
        self.assertEqual(self.call('/requests/pickup-outcomes', 'admin')[0]['asset_code'], 'A1')

    def test_finish_pickup_can_mark_all_items_not_taken(self):
        asset_ids = self.assets[:1]
        request = self.request(asset_ids)
        request_id = request['request_id']
        self.finish(request_id, [request['items'][0]['request_item_id']])
        result = self.call(
            f'/requests/{request_id}/checkout/finish',
            payload={'asset_ids': [], 'pickup_scope': asset_ids},
        )
        self.assertEqual(result['status'], 'COMPLETED')
        self.assertEqual(result['not_taken_asset_ids'], asset_ids)
        self.assertEqual(self.call('/requests/my-actions'), [])
        self.assertEqual(self.call('/requests/pickup-outcomes', 'second'), [])

    def test_same_submission_returns_original_even_after_availability_changes(self):
        from app.routes.requests import create_request
        from app.schemas.request import AssetRequestCreate

        submission_id = str(uuid4())
        payload = {'asset_ids': self.assets[:2], 'purpose': 'Retry test', 'submission_id': submission_id}

        def submit(_):
            return asyncio.run(create_request(AssetRequestCreate(**payload), self.roles['user']))

        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = executor.map(submit, range(2))
        self.assertEqual(first.request_id, second.request_id)
        self.assertCountEqual([item.request_item_id for item in first.items],
                              [item.request_item_id for item in second.items])

        with psycopg.connect(DSN) as db:
            db.execute("UPDATE assets SET status = 'DAMAGED' WHERE asset_id = %s", (self.assets[0],))
            self.assertEqual(db.execute("SELECT count(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM request_items").fetchone()[0], 2)

        replay = self.call('/requests', payload=payload, expected=201)
        self.assertEqual(replay['request_id'], str(first.request_id))
        self.call('/requests', payload={**payload, 'purpose': 'Changed'}, expected=409)

    def test_unavailable_asset_rejects_entire_new_request(self):
        with psycopg.connect(DSN) as db:
            db.execute("UPDATE assets SET status = 'CHECKED_OUT' WHERE asset_id = %s", (self.assets[1],))
        result = self.call('/requests', payload={
            'asset_ids': self.assets[:2], 'submission_id': str(uuid4()),
        }, expected=409)
        self.assertIn('A1 is no longer available', result['detail'])
        with psycopg.connect(DSN) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM requests").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM request_items").fetchone()[0], 0)

    def test_request_picker_keeps_kit_membership_and_limits_payload(self):
        picker = self.call('/requests/equipment', 'manager')
        self.assertEqual({kit['kit_code'] for kit in picker['kits']}, {'E', 'G', 'K'})
        self.assertTrue(all(set(kit) == {'kit_id', 'kit_code', 'kit_name'} for kit in picker['kits']))
        assets = {asset['asset_code']: asset for asset in picker['assets']}
        self.assertEqual(len(assets), 5)
        self.assertFalse(assets['A0']['eligible'])
        self.assertTrue(assets['A1']['eligible'])
        self.assertNotIn('current_possession_id', assets['A0'])
        self.assertNotIn('notes', assets['A0'])

    def test_bulk_request_creates_each_unique_item_for_same_day(self):
        response = self.call('/requests', payload={
            'asset_ids': self.assets + [self.assets[0]],
            'requested_kit_id': str(self.kit),
            'needed_from': '2026-12-19T00:00:00+05:30',
            'needed_until': '2026-12-19T23:59:59.999+05:30',
        }, expected=201)
        self.assertCountEqual([item['asset_id'] for item in response['items']], self.assets)
        self.assertTrue(all(item['item_status'] == 'REQUESTED' for item in response['items']))
        with psycopg.connect(DSN) as db:
            self.assertEqual(db.execute(
                "SELECT count(*) FROM request_items WHERE request_id=%s AND approval_status='PENDING'",
                (response['request_id'],),
            ).fetchone()[0], len(self.assets))

    def test_inventory_contracts_and_empty_kit(self):
        for actor in ('user','manager','admin','developer'):
            inventory = self.call('/assets', actor)
            self.assertEqual(inventory[0], self.call('/assets/'+self.assets[0], actor))
            kits = self.call('/kits', actor)
            self.assertEqual([k['kit_code'] for k in kits], ['E','G','K'])
            self.assertEqual(kits[0]['assets'], [])
            self.assertEqual(kits[0]['asset_count'], 0)
            self.assertEqual([r['asset_code'] for r in kits[-1]['assets']], ['A0','A1','A2','A4'])
            self.assertEqual(self.call('/kits/'+str(self.kit), actor)['assets'][0]['asset_id'], self.assets[0])
        self.call('/assets/'+str(uuid4()), expected=404)
        self.call('/assets/no-uuid', expected=422)

    def test_archive_hides_closed_history_but_preserves_active_and_new_requests(self):
        old_closed = self.request([self.assets[0]])['request_id']
        old_active = self.request([self.assets[1]])['request_id']
        old_unverified = self.request([self.assets[2]])['request_id']
        new_closed = self.request([self.assets[3]])['request_id']
        with psycopg.connect(DSN) as db:
            db.execute("""
                UPDATE requests SET created_at = '2025-01-01'
                WHERE request_id = ANY(%s::uuid[])
            """, ([old_closed, old_active, old_unverified],))
            db.execute("""
                UPDATE requests SET status = 'COMPLETED'
                WHERE request_id = ANY(%s::uuid[])
            """, ([old_closed, old_unverified, new_closed],))
            db.execute("""
                UPDATE request_items SET item_status = 'MISSING' WHERE request_id = %s
            """, (old_unverified,))

        history = self.call('/requests/history')
        self.assertEqual(
            {row['request_id'] for row in history['items']},
            {old_active, old_unverified, new_closed},
        )
        self.assertIn(old_closed, {row['request_id'] for row in self.call('/requests')})

    def test_history_stable_with_equal_timestamps_and_new_insert(self):
        ids = [self.request([self.assets[0]])['request_id'] for _ in range(5)]
        self.request([self.assets[1]],'other')
        with psycopg.connect(DSN) as db:
            db.execute("UPDATE requests SET created_at='2026-01-01'")
        page = self.call('/requests/history?limit=2')
        seen = [r['request_id'] for r in page['items']]
        self.request([self.assets[2]])
        from urllib.parse import urlencode
        while page['next_cursor']:
            page = self.call('/requests/history?limit=2&'+urlencode(page['next_cursor']))
            seen += [r['request_id'] for r in page['items']]
        self.assertEqual(seen, sorted(ids,reverse=True))
        self.call('/requests/history?before_id='+str(uuid4()),expected=422)

    def test_queue_scope_and_lifecycle(self):
        picked = self.request(self.assets[:3])
        req = picked['request_id']
        items = [item['request_item_id'] for item in picked['items']]
        by_asset = {item['asset_id']: item['request_item_id'] for item in picked['items']}
        own = [by_asset[self.assets[0]],by_asset[self.assets[2]]]
        self.call('/requests/review-queue',expected=403)
        self.assertEqual([r['request_id'] for r in self.call('/requests/review-queue','manager')],[req])
        self.finish(req,items,'manager',expected=409)
        self.finish(req,items,'user',expected=403)
        self.finish(req,own,'manager',selected=[by_asset[self.assets[0]]])
        self.assertEqual(self.call('/requests/review-queue','manager'),[])
        self.assertFalse(self.call('/requests/action-summary')['has_checkout_actions'])
        self.finish(req,[by_asset[self.assets[1]]],'second')
        self.assertTrue(self.call('/requests/action-summary')['has_checkout_actions'])
        self.assertEqual(self.call('/requests/my-actions','other'),[])
        self.assertEqual(self.call('/assets/'+self.assets[0])['current_possession_id'], self.roles['manager']['person_id'])
        for asset in self.assets[:2]:
            self.call(f'/requests/{req}/checkout',payload={'asset_ids':[asset]})
            self.assertEqual(self.call('/assets/'+asset)['current_possession_id'], self.roles['user']['person_id'])
        self.call(f'/requests/{req}/checkout',payload={'asset_ids':[self.assets[0]]},expected=400)
        self.call('/assets/direct-return','admin',{'asset_ids':[self.assets[0]]},409)
        for asset in self.assets[:2]:
            self.call(f'/requests/{req}/return',payload={'asset_ids':[asset]})
            self.assertEqual(self.call('/assets/'+asset)['current_possession_id'], self.roles['user']['person_id'])
        self.call(f'/requests/{req}/return/finish','user',{'asset_ids':self.assets[:2],'finish_scope':self.assets[:2]},403)
        result = self.call(f'/requests/{req}/return/finish','admin',{'asset_ids':[self.assets[0]],'finish_scope':self.assets[:2]})
        self.assertEqual(result['missing_asset_ids'],[self.assets[1]])
        self.assertEqual(self.call('/assets/'+self.assets[1])['status'],'MISSING')
        self.call('/assets/'+self.assets[1]+'/status','admin',{'to_status':'AVAILABLE'},409)
        result = self.call(f'/requests/{req}/return/finish','developer',{'asset_ids':[self.assets[1]],'finish_scope':[self.assets[1]]})
        self.assertEqual(result['status'],'COMPLETED')
        self.assertEqual(self.call('/assets/'+self.assets[1])['status'],'AVAILABLE')
        self.assertEqual(self.call('/assets/'+self.assets[1])['current_possession_id'], self.roles['second']['person_id'])
        timeless = datetime(2026,1,1,tzinfo=timezone.utc)
        with psycopg.connect(DSN) as db:
            db.execute("UPDATE asset_movements SET created_at=%s WHERE asset_id=%s",(timeless,self.assets[1]))
        legacy = self.call(f'/assets/{self.assets[1]}/movements')
        page = self.call(f'/assets/{self.assets[1]}/movements/page?limit=1')
        from urllib.parse import urlencode
        seen = list(page['items'])
        while page['next_cursor']:
            page = self.call(f'/assets/{self.assets[1]}/movements/page?limit=1&'+urlencode(page['next_cursor']))
            seen.extend(page['items'])
        self.assertEqual([r['movement_id'] for r in seen], sorted((r['movement_id'] for r in legacy),reverse=True))
        self.assertEqual([r['to_status'] for r in legacy].count('MISSING'),1)

    def test_kit_cancellation_conflict_and_direct_handoff(self):
        kit = self.request([self.assets[0]],kit=self.kit)
        self.assertEqual(kit['request_type'],'KIT')
        self.call('/requests/'+kit['request_id']+'/cancel','other',{},403)
        self.call('/requests/'+kit['request_id']+'/cancel','user',{})
        first = self.request([self.assets[0]])
        second = self.request([self.assets[0]],'other')
        self.finish(first['request_id'],[first['items'][0]['request_item_id']])
        self.assertEqual(self.call('/requests/'+second['request_id'],'other')['status'],'REJECTED')
        asset = self.assets[4]
        self.call('/assets/direct-checkout','user',{'asset_ids':[asset]},403)
        self.call('/assets/direct-checkout','manager',{'asset_ids':[asset]})
        self.call('/assets/direct-return','manager',{'asset_ids':[asset]})
        record = self.call('/assets/'+asset)
        self.assertIsNone(record['current_possession_id'])
        self.assertEqual(record['responsible_person_id'],self.roles['manager']['person_id'])

    def test_dashboard_and_general_kit_visibility(self):
        req = self.request([self.assets[3]])
        self.finish(req['request_id'],[req['items'][0]['request_item_id']])
        self.call(f"/requests/{req['request_id']}/checkout",payload={'asset_ids':[self.assets[3]]})
        self.call(f"/requests/{req['request_id']}/return",payload={'asset_ids':[self.assets[3]]})
        for actor in ('manager','second','admin','developer'):
            self.assertEqual(self.call('/requests/review-queue',actor)[0]['request_id'],req['request_id'])
            summary = self.call('/requests/dashboard-summary',actor)
            self.assertEqual(summary['total'],len(self.call('/requests',actor)))
            self.assertEqual(summary['review_count'],1)
        self.call('/requests/dashboard-summary',expected=403)
        with psycopg.connect(DSN) as db:
            db.execute("UPDATE kits SET active=false WHERE kit_id=%s",(self.general,))
            db.execute("SET LOCAL ROLE authenticated")
            assets = db.execute('SELECT status,kit_id FROM assets').fetchall()
            kits = db.execute('SELECT kit_id,is_general FROM kits WHERE active').fetchall()
            result = db.execute('SELECT dashboard_inventory_summary()').fetchone()[0]
            self.assertEqual(result['total_assets'],len(assets))
            self.assertEqual(result['team_counts'],{'PHX':sum(kit in dict(kits) for _,kit in assets)})
            self.assertEqual(result['general_kits'],sum(general for _,general in kits))
        self.call(f"/requests/{req['request_id']}/return/finish",'second',
                  {'asset_ids':[self.assets[3]],'finish_scope':[self.assets[3]]})

    def test_concurrent_duplicate_checkout_and_transaction_rollback(self):
        from app.routes.requests import declare_checkout
        from app.schemas.request import AssetCheckoutDeclare
        from fastapi import HTTPException

        req = self.request(self.assets[:2])
        self.finish(req['request_id'],[row['request_item_id'] for row in req['items']])
        with psycopg.connect(DSN) as db:
            db.execute("UPDATE assets SET status='DAMAGED' WHERE asset_id=%s",(self.assets[1],))
        self.call(f"/requests/{req['request_id']}/checkout",payload={'asset_ids':self.assets[:2]},expected=400)
        self.assertEqual(self.call('/assets/'+self.assets[0])['status'],'AVAILABLE')
        def checkout():
            try:
                asyncio.run(declare_checkout(req['request_id'],AssetCheckoutDeclare(asset_ids=[self.assets[0]]),self.roles['user']))
                return 200
            except HTTPException as exc:
                return exc.status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(lambda _: checkout(),range(2))),[200,400])
        self.assertEqual(len(self.call(f'/assets/{self.assets[0]}/movements')),1)

    def test_individual_decisions_and_failed_write_rollback(self):
        req = self.request(self.assets[:2])
        for item in req['items']:
            self.call(
                f"/requests/{req['request_id']}/items/{item['request_item_id']}/decide",
                'developer', {'decision': 'APPROVED'},
            )
        with psycopg.connect(DSN) as db:
            db.execute("""
                CREATE FUNCTION test_abort_movement() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'synthetic write failure';
                END;
                $$;
                CREATE TRIGGER test_abort_movement BEFORE INSERT ON asset_movements
                FOR EACH ROW EXECUTE FUNCTION test_abort_movement();
            """)
        try:
            from app.routes.requests import declare_checkout
            from app.schemas.request import AssetCheckoutDeclare
            with self.assertRaises(asyncpg.RaiseError):
                asyncio.run(declare_checkout(
                    req['request_id'], AssetCheckoutDeclare(asset_ids=self.assets[:2]), self.roles['user'],
                ))
            self.assertEqual(self.call('/assets/'+self.assets[0])['status'], 'AVAILABLE')
            record = self.call('/requests/'+req['request_id'])
            self.assertEqual(record['status'], 'APPROVED')
            self.assertTrue(all(row['item_status'] == 'REQUESTED' for row in record['items']))
        finally:
            with psycopg.connect(DSN) as db:
                db.execute('DROP TRIGGER test_abort_movement ON asset_movements; DROP FUNCTION test_abort_movement()')

    def test_simultaneous_requests_for_the_same_asset(self):
        from app.routes.requests import create_request
        from app.schemas.request import AssetRequestCreate

        def submit(actor):
            return asyncio.run(create_request(AssetRequestCreate(asset_ids=[self.assets[0]]), self.roles[actor]))
        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = executor.map(submit, ['user', 'other'])
        self.assertNotEqual(first.request_id, second.request_id)
        self.finish(str(first.request_id), [str(first.items[0].request_item_id)])
        self.assertEqual(self.call('/requests/'+str(second.request_id), 'other')['status'], 'REJECTED')

    def test_authentication_rejects_missing_and_expired_token(self):
        import jwt
        from unittest.mock import patch
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        claims = {'sub':self.roles['user']['auth_id'],'aud':'authenticated',
                  'iss':'https://example.invalid/auth/v1','exp':datetime(2099,1,1,tzinfo=timezone.utc)}
        self.assertIn(self.client.get('/api/assets').status_code,(401,403))
        with patch('app.auth._jwks_client.get_signing_key_from_jwt') as signing:
            signing.return_value.key = key.public_key()
            valid = jwt.encode(claims,key,algorithm='RS256')
            me = self.client.get('/api/auth/me',headers={'Authorization':'Bearer '+valid})
            self.assertEqual(me.status_code,200,me.text)
            self.assertEqual(me.json()['team_code'],'PHX')
            claims['sub']=self.roles['admin']['auth_id']
            admin = jwt.encode(claims,key,algorithm='RS256')
            me = self.client.get('/api/auth/me',headers={'Authorization':'Bearer '+admin})
            self.assertEqual(me.json()['system_role'],'ADMIN')
            claims['exp']=datetime(2000,1,1,tzinfo=timezone.utc)
            expired = jwt.encode(claims,key,algorithm='RS256')
            self.assertEqual(self.client.get('/api/auth/me',headers={'Authorization':'Bearer '+expired}).status_code,401)
