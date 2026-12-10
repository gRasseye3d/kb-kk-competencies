"""Generation orchestration and staging, entirely offline."""
import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import llm_client, wsgi
from app.handlers import question_imports as imports
from app.utils import ConflictError, json_response


PAGE = '00000000-0000-0000-0000-000000000001'
REV = '00000000-0000-0000-0000-000000000002'
COMPETENCY = {'id': REV, 'code': 'SOURCE', 'name': 'Article competency'}
SELECTED = {'competency': COMPETENCY, 'competency_current_code': 'SOURCE', 'profile_id': PAGE}
USER = {'user_id': PAGE, 'roles': ['kk_responsible'], 'csrf_token': 'local-secret'}
RESPONSE = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.data = {'csrf': 'local-secret', 'source_page_id': PAGE, 'source_revision_id': REV,
                     'settings': {'questions_count': 2, 'answers_count': 3, 'topics': ['Topic']}}
        self.req = SimpleNamespace(user=USER.copy(), environ={'CONTENT_LENGTH': '500'},
                                   json=lambda: self.data)
        self.generated = llm_client.GeneratedResponse(RESPONSE, json.dumps(RESPONSE),
                                                       'http://service.invalid' + llm_client.PATH)
        self.active = 0
        self.transactions = 0

    @contextlib.contextmanager
    def transaction(self):
        self.transactions += 1
        self.active += 1
        try:
            yield object()
        finally:
            self.active -= 1

    @contextlib.contextmanager
    def orchestration(self):
        self.transactions = 0
        with patch.object(imports.db, 'transaction', side_effect=self.transaction), \
             patch.object(imports, 'generation_actor', return_value=('department', USER)) as actor, \
             patch.object(imports, 'generation_source', return_value=SELECTED) as source, \
             patch.object(imports.llm_client, 'generate') as network, \
             patch.object(imports, 'stage_generated', return_value=json_response({'id': PAGE})) as stage:
            def perform(body):
                self.assertEqual(self.active, 0, 'Open DB transaction during external call')
                self.assertEqual(self.transactions, 1)
                return self.generated
            network.side_effect = perform
            yield actor, source, network, stage

    def test_exact_uuid_body_two_transactions_and_shared_adapter(self):
        # Untrusted extras must not be propagated even if they resemble service settings.
        self.data.update(endpoint='http://attacker.invalid', article_text='PRIVATE', cookies='PRIVATE')
        self.data['settings']['revision'] = 'PRIVATE'
        with self.orchestration() as (actor, source, network, stage):
            result = imports.generate(self.req)
        body = {'questions_count': 2, 'answers_count': 3,
                'topics': ['Topic'], 'page_ids': [PAGE]}
        network.assert_called_once_with(body)
        self.assertEqual(self.transactions, 2)
        self.assertEqual(actor.call_count, 2)
        self.assertEqual(source.call_count, 2)
        self.assertEqual(result.status, '200 OK')
        self.assertEqual(stage.call_args.args[3], {'page_id': PAGE, 'revision_id': REV,
            'provenance': 'request_completed', 'competency': COMPETENCY, 'competency_current_code': 'SOURCE'})
        self.assertEqual(stage.call_args.kwargs['generation'], {
            'request': body, 'endpoint': self.generated.endpoint,
            'revision_pinned': False, 'content_verified': False})
        self.assertEqual(stage.call_args.kwargs['response_text'], self.generated.text)

    def test_default_counts_and_optional_topics(self):
        self.data['settings'] = {}
        with self.orchestration() as (_, _, network, _):
            imports.generate(self.req)
        network.assert_called_once_with({'questions_count': 5, 'answers_count': 4,
                                        'page_ids': [PAGE], 'topics': []})

    def test_snapshot_name_never_injected_and_user_topics_deduplicated(self):
        name = 'К' * 255
        selected = dict(SELECTED, competency=dict(COMPETENCY, name=name))
        self.data['settings']['topics'] = [' Topic ', 'topic', 'Other']
        with self.orchestration() as (_, source, network, _):
            source.return_value = selected
            imports.generate(self.req)
        self.assertEqual(network.call_args.args[0]['topics'], ['Topic', 'Other'])
        self.assertEqual(network.call_args.args[0]['page_ids'], [PAGE])
        self.assertEqual(imports.generation_topics(COMPETENCY, [' article competency ', 'Other']),
                         ['article competency', 'Other'])
        self.assertEqual(imports.generation_topics(dict(COMPETENCY, name=name), []), [])

    def test_zero_and_ten_explicit_topics_accepted(self):
        for topics in ([], [str(i) for i in range(10)]):
            with self.subTest(topics=topics), self.orchestration() as (_, _, network, _):
                self.data['settings']['topics'] = topics
                imports.generate(self.req)
            self.assertEqual(network.call_args.args[0]['topics'], topics)

    def test_settings_uuid_csrf_and_bounds_before_network_or_db(self):
        for change in ({'source_page_id': 42}, {'source_revision_id': 'bad'},
                       {'settings': None}, {'settings': {'questions_count': True}},
                       {'settings': {'questions_count': 31}}, {'settings': {'answers_count': 1}},
                       {'settings': {'topics': ['x'] * 11}}, {'settings': {'topics': ['']}},
                       {'settings': {'topics': ['x' * 201]}}, {'csrf': 'bad'}):
            with self.subTest(change=change), patch.dict(self.data, change), \
                 patch.object(imports.db, 'transaction') as txn, \
                 patch.object(llm_client, 'generate') as network:
                with self.assertRaises((ValueError, PermissionError)):
                    imports.generate(self.req)
                txn.assert_not_called()
                network.assert_not_called()

    def test_authorization_and_source_denied_before_network(self):
        for target, exc in (('generation_actor', PermissionError('Role required')),
                            ('generation_source', ConflictError('Selected source revision changed'))):
            with self.subTest(target=target), self.orchestration() as (actor, source, network, stage):
                (actor if target == 'generation_actor' else source).side_effect = exc
                with self.assertRaises(type(exc)):
                    imports.generate(self.req)
                network.assert_not_called()
                stage.assert_not_called()

    def test_post_request_role_acl_revision_or_department_changes_no_partial_import(self):
        for change in ('role', 'inactive', 'appointment', 'acl', 'revision', 'department'):
            with self.subTest(change=change), self.orchestration() as (actor, source, network, stage):
                if change in ('role', 'inactive', 'appointment'):
                    actor.side_effect = [('department', USER), PermissionError('Authority changed')]
                elif change == 'department':
                    actor.side_effect = [('department', USER), ('other-department', USER)]
                else:
                    source.side_effect = [SELECTED, ConflictError('Source changed')]
                with self.assertRaises((PermissionError, ConflictError)):
                    imports.generate(self.req)
                network.assert_called_once()
                stage.assert_not_called()
                self.assertEqual(self.active, 0)

    def test_competency_code_snapshot_or_active_map_switch_during_http_no_import(self):
        for changed in (dict(SELECTED, competency_current_code='RENAMED'),
                        dict(SELECTED, competency=dict(COMPETENCY, id=PAGE)),
                        dict(SELECTED, competency=dict(COMPETENCY, name='Changed snapshot')),
                        dict(SELECTED, profile_id=REV)):
            with self.subTest(changed=changed), self.orchestration() as (_, source, network, stage):
                source.side_effect = [SELECTED, changed]
                with self.assertRaises(ConflictError):
                    imports.generate(self.req)
                network.assert_called_once()
                stage.assert_not_called()

    def test_missing_competency_never_calls_service(self):
        with self.orchestration() as (_, source, network, stage):
            source.side_effect = ConflictError('Article competency required', code='article_competency_required')
            with self.assertRaises(ConflictError) as error:
                imports.generate(self.req)
            self.assertEqual(error.exception.code, 'article_competency_required')
            network.assert_not_called()
            stage.assert_not_called()

    def test_second_check_uses_database_roles_not_stale_request_user(self):
        for roles in ([], [{'code': 'kk_responsible'}]):
            with self.subTest(roles=roles), \
                 patch.object(imports.db, 'query', side_effect=[
                     {'user_id': PAGE, 'department_id': REV}, roles]) as query, \
                 patch.object(imports, 'department') as department:
                _, fresh = imports.generation_actor(None, PAGE)
            self.assertEqual(fresh['roles'], [r['code'] for r in roles])
            self.assertIsNot(fresh, USER)
            self.assertIn('is_active', query.call_args_list[0].args[0])
            self.assertIn('user_roles', query.call_args_list[1].args[0])
            department.assert_called_once_with(None, REV, fresh, 'responsible')
        with patch.object(imports.db, 'query', return_value=None):
            with self.assertRaises(PermissionError):
                imports.generation_actor(None, PAGE)

    def test_upstream_error_json_contract_and_no_second_transaction(self):
        for error in (llm_client.LLMError('llm_not_configured', '503 Service Unavailable'),
                      llm_client.LLMError('llm_timeout', '504 Gateway Timeout'),
                      llm_client.LLMError('llm_request_rejected', upstream_status=422),
                      llm_client.LLMError('llm_invalid_response')):
            with self.subTest(code=error.code), self.orchestration() as (_, _, network, stage):
                self.transactions = 0
                network.side_effect = error
                result = imports.generate(self.req)
                self.assertEqual((result.status, json.loads(result.body)), (error.status, error.payload()))
                self.assertEqual(self.transactions, 1)
                stage.assert_not_called()

    def test_raw_response_and_metadata_preserved_with_server_competency_no_approval(self):
        text = ('{"questions":[{"question":"Q","options":["A","B"],"correct_answer":99},42],'
                '"metadata":{"exact":1.234567890123456789,"untrusted":"<html>"}}')
        response, _ = imports.validation.parse(text)
        source = {'page_id': PAGE, 'revision_id': REV, 'provenance': 'request_completed',
                  'competency': COMPETENCY, 'competency_current_code': 'SOURCE'}
        with patch.object(imports.db, 'query', return_value={'id': PAGE}) as query, \
             patch.object(imports.db, 'execute') as execute, \
              patch.object(imports.validation, 'validate', return_value=[]):
            result = imports.stage_generated(None, 'department', USER, source,
                {'questions_count': 3}, response, generation={'request': {'page_ids': [PAGE]}}, response_text=text)
        serialized = query.call_args.args[1][3]
        self.assertIn(text, serialized)
        self.assertIn('1.234567890123456789', serialized)
        self.assertEqual(json.loads(serialized)['response'], json.loads(text))
        self.assertEqual(json.loads(result.body)['total'], 2)
        self.assertIn('warning', json.loads(result.body))
        for call in execute.call_args_list:
            sql, params = call.args
            self.assertIn("payload->'response'->'questions'", sql)
            self.assertEqual(params[-2], 'invalid')
            edited = json.loads(params[3])
            self.assertEqual(edited['competency_code'], 'SOURCE')
            self.assertFalse(any(option['is_correct'] for option in edited['options']))
            self.assertNotIn('INSERT INTO questions(', sql)

    def test_valid_ai_question_pending_uses_canonical_code_not_raw_or_snapshot_code(self):
        source = {'page_id': PAGE, 'revision_id': REV, 'competency': COMPETENCY,
                  'competency_current_code': 'CURRENT'}
        raw = dict(RESPONSE['questions'][0], competency_code='UNTRUSTED')
        with patch.object(imports.db, 'query', return_value={'id': PAGE}), \
             patch.object(imports.db, 'execute') as execute, \
             patch.object(imports.validation, 'validate', return_value=[]):
            imports.stage_generated(None, 'department', USER, source, {}, {'questions': [raw]})
        params = execute.call_args.args[1]
        self.assertEqual(params[-1], 'pending')
        self.assertEqual(json.loads(params[3]), raw)
        self.assertEqual(json.loads(params[4])['competency_code'], 'CURRENT')

    def test_wsgi_article_competency_conflict_code_is_public_but_details_are_not(self):
        for code in ('article_competency_required', 'private_internal_code'):
            with self.subTest(code=code), patch('app.router.current_user', return_value=USER), \
                    patch.object(wsgi.app_router, 'dispatch',
                    side_effect=ConflictError('Source unavailable', code=code,
                                              details={'private_snapshot': 'MUST_NOT_LEAK'})):
                statuses = []
                raw = b''.join(wsgi.application({'REQUEST_METHOD': 'POST', 'PATH_INFO': '/api/testing/imports/generate'},
                    lambda status, headers: statuses.append(status)))
                self.assertEqual(statuses, ['409 Conflict'])
                expected = {'error': 'Source unavailable'}
                if code == 'article_competency_required':
                    expected['code'] = code
                self.assertEqual(json.loads(raw), expected)

    def test_registered_wsgi_route_and_safe_error_fields(self):
        raw = json.dumps(self.data).encode()
        env = dict(REQUEST_METHOD='POST', PATH_INFO='/api/testing/imports/generate',
                   CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(raw)),
                   **{'wsgi.input': io.BytesIO(raw)})
        statuses = []
        with patch('app.router.current_user', return_value=USER), self.orchestration() as (_, _, network, stage):
            network.side_effect = llm_client.LLMError('llm_request_rejected', upstream_status=422)
            raw = b''.join(wsgi.application(env, lambda status, headers: statuses.append(status)))
        self.assertEqual(statuses, ['502 Bad Gateway'])
        self.assertEqual(json.loads(raw)['upstream_status'], 422)
        stage.assert_not_called()


if __name__ == '__main__':
    unittest.main()
