"""Complete release bundles and local task catalog; no provider calls."""
import copy,os,shutil,tempfile,unittest
os.environ.setdefault('LITELLM_LOCAL_MODEL_COST_MAP','True')
from pathlib import Path
from unittest.mock import patch
import component_versions as versions
from common import dump,read


class ComponentBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.patch=patch.object(versions,'COMPONENTS',self.root/'components');self.patch.start()

    def tearDown(self):
        self.patch.stop();self.temp.cleanup()

    def test_question_patch_preserves_full_population_and_local_subsets(self):
        parent=versions.ensure_builtin('tasks','retail','en')
        original=versions.read_task_rows(parent);self.assertEqual(len(original),114)
        changed=copy.deepcopy(original[0]);changed['task']['user_scenario']['instructions']['reason_for_call']='A NEW QUESTION VERSION'
        child=versions.publish_component('tasks','retail','en','builtin-v1','题目v2','只改一道',
                                        [changed],subsets={'only_this_case':[changed['canonical_id']]})
        _,directory=versions.get_component('tasks','retail','en',child['id'])
        rows=versions.read_task_rows(directory)
        self.assertEqual(len(rows),114)
        self.assertEqual(rows[0]['task'],changed['task'])
        self.assertEqual(rows[1:],original[1:])
        self.assertEqual(len(list((directory/'tasks').glob('*.json'))),114)
        self.assertFalse((directory/'tasks.json').exists())
        self.assertEqual(read(directory/'subsets.json')['retail_50'],read(parent/'subsets.json')['retail_50'])
        self.assertEqual(len(versions.task_rows('retail','en',child['id'],'retail_50')),50)
        self.assertEqual(len(versions.task_rows('retail','en',child['id'],'retail_114')),114)
        # A complete child remains readable after its parent and shared source disappear.
        parent.rename(parent.with_name('parent-unavailable'))
        with patch.object(versions,'SOURCE',self.root/'no-shared-source'):
            catalog={s['name']:s for s in versions.version_task_catalog('retail','en',child['id'])}
            self.assertEqual(catalog['only_this_case']['count'],1)
            self.assertEqual(catalog['retail_114']['count'],114)
        self.assertFalse(parent.exists(),'reading a child must not recreate the builtin parent')

    def test_assertion_only_change_keeps_database_and_composition_code(self):
        base=versions.publish_component('standard','retail','en','builtin-v1','标准v1','',
                                        {'evaluation_type':'env','custom_setting':'retain-me'})
        parent=versions.get_component('standard','retail','en',base['id'])[1]
        child=versions.publish_component('standard','retail','en',base['id'],'标准v2','只改断言提示',
                                        {'extra_judge_instructions':'NEW ASSERTION GUIDELINE'})
        directory=versions.get_component('standard','retail','en',child['id'])[1]
        self.assertEqual(read(directory/'settings.json'),{'evaluation_type':'env','custom_setting':'retain-me','extra_judge_instructions':'NEW ASSERTION GUIDELINE'})
        for name in ('evaluator_env.py','evaluator.py','evaluator_nl_assertions.py','evaluator_communicate.py'):
            relative='code/tau2/evaluator/'+name
            self.assertEqual((parent/relative).read_bytes(),(directory/relative).read_bytes())
        parent.rename(parent.with_name('unavailable-parent'))
        self.assertEqual(versions.get_component('standard','retail','en',child['id'])[0]['id'],child['id'])
        (directory/'code/tau2/evaluator/evaluator_env.py').unlink()
        with self.assertRaisesRegex(ValueError,'版本内容不完整'):
            versions.get_component('standard','retail','en',child['id'])

    def test_missing_question_is_rejected_instead_of_reading_another_version(self):
        directory=versions.ensure_builtin('tasks','retail','en')
        first=read(directory/'tasks.index.json')[0]
        (directory/first['file']).unlink()
        with self.assertRaisesRegex(ValueError,'版本内容不完整'):
            versions.get_component('tasks','retail','en')

    def test_long_telecom_ids_have_short_collision_safe_filenames(self):
        original=versions.read_task_rows(versions.ensure_builtin('tasks','retail','en'))[0]
        rows=[]
        for ending in ('a','b'):
            row=copy.deepcopy(original);row['id']='[mobile_data_issue]'+('long-state|'*40)+ending
            row['task']['id']=row['id'];rows.append(row)
        directory=self.root/'long-id-population';directory.mkdir()
        versions.write_task_rows(directory,rows)
        index=read(directory/'tasks.index.json')
        self.assertNotEqual(index[0]['file'],index[1]['file'])
        self.assertTrue(all(len(Path(item['file']).name)<80 for item in index))
        self.assertEqual([row['id'] for row in versions.read_task_rows(directory)],[row['id'] for row in rows])

    def test_migration_keeps_population_and_does_not_touch_run_snapshots(self):
        directory=versions.ensure_builtin('tasks','retail','en')
        rows=versions.read_task_rows(directory);subsets=read(directory/'subsets.json')
        legacy=self.root/'legacy';legacy.mkdir()
        dump(legacy/'version.json',dict(id='legacy-v1',kind='tasks',domain='retail',language='en',name='历史完整版本'))
        dump(legacy/'tasks.json',rows);dump(legacy/'subsets.json',subsets)
        published=directory.parent/'legacy-v1';shutil.copytree(legacy,published)
        snapshot=self.root/'run-snapshot';shutil.copytree(legacy,snapshot)
        before={p.name:p.read_bytes() for p in snapshot.iterdir()}
        versions.migrate_component_versions()
        self.assertEqual(versions.read_task_rows(published),rows)
        self.assertEqual(read(published/'subsets.json'),subsets)
        self.assertFalse((published/'tasks.json').exists())
        self.assertTrue((published/'tasks.index.json').exists())
        self.assertEqual({p.name:p.read_bytes() for p in snapshot.iterdir()},before)
        self.assertEqual(versions.migrate_component_versions(),[])


if __name__=='__main__':unittest.main()
