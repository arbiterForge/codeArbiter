"""Pure installed-Sandbox wiring controls; no Docker/npm/API execution."""
import copy,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import major_qualification_report as reports
import test_observe_sandbox_installed_docker as fixtures

JOB="[CHECK] | [SBX ] | Installed shipped bundle <docker>"
class WiringContracts(unittest.TestCase):
    def fixture(self,root):
        expected,observed,payloads=fixtures.fixture(root)
        req={k:expected[k] for k in ('source_commit','source_tree','ci_run_id')}
        req.update(cells=['installed:sandbox:docker'],cell_jobs={'installed:sandbox:docker':JOB})
        job={'id':23,'name':JOB,'run_id':17,'run_attempt':1,'status':'in_progress'}
        selections={'schema':reports.SELECTIONS,'groups':[{'id':'sandbox-live','job':JOB,'payload_name':'artifact-sandbox-plugin-{source_commit}-{run_attempt}','observation':'sandbox-live','proof_kind':'live-host','selectors':[r['id'] for r in observed['tests']],'cells':['installed:sandbox:docker'],'scope':'Three real shipped CLI cases only.'}]}
        admitted={'tests':observed['tests'],'payload_artifact_ids':[71],'payloads':list(payloads.values()),'primary_payload_name':next(iter(payloads)),'installed_cells':['installed:sandbox:docker']}
        return req,job,selections,observed,payloads,admitted
    def test_closed_sandbox_dispatch_can_transport_one_original_artifact(self):
        import types
        with tempfile.TemporaryDirectory() as raw:
            req,job,selections,observed,payloads,admitted=self.fixture(Path(raw))
            module=types.ModuleType('sandbox_live_report_profile');module.admit=mock.Mock(return_value=admitted)
            with mock.patch.dict(sys.modules,{'sandbox_live_report_profile':module}):
                result=reports.build_report(req,job_name=JOB,job_id=23,selections=selections,observations={'sandbox-live':observed},payloads=payloads,producer_job=job,runtime_acquisitions={'sandbox-live':{'unit':'receipt'}})
            self.assertEqual(result['schema'],'codearbiter-major-qualification/3')
            self.assertEqual(result['results'][0]['payload_artifact_ids'],[71])
            self.assertEqual(len(result['payloads']),1)
            self.assertEqual(module.admit.call_count,1)
            self.assertEqual(module.admit.call_args.kwargs['runtime_acquisition'],{'unit':'receipt'})
    def test_artifact_attempt_comes_from_actual_owning_job_not_observation(self):
        with tempfile.TemporaryDirectory() as raw:
            req,job,selections,observed,payloads,admitted=self.fixture(Path(raw))
            for bad in [None,{**job,'id':24},{**job,'name':'other'},{**job,'run_id':18},{**job,'run_attempt':True},{**job,'status':'completed'}]:
                with self.subTest(job=bad),self.assertRaises(ValueError):
                    reports.build_report(req,job_name=JOB,job_id=23,selections=selections,observations={'sandbox-live':observed},payloads=payloads,producer_job=bad)

class CoordinatorContracts(unittest.TestCase):
    def fixture(self):
        import coordinate_sandbox_installed as c
        req={'source_commit':'a'*40,'source_tree':'b'*40,'ci_run_id':17,'cell_jobs':{'installed:sandbox:docker':JOB}}
        env={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'arbiterForge/codeArbiter','GITHUB_EVENT_NAME':'push','GITHUB_REF':'refs/heads/major/state-contracts','GITHUB_RUN_ATTEMPT':'2'}
        job={'id':23,'name':JOB,'run_id':17,'run_attempt':2,'status':'in_progress','steps':[{'name':c.UPLOAD_STEP,'status':'completed','conclusion':'success','started_at':'2026-11-14T10:00:00Z','completed_at':'2026-11-14T10:01:00Z'}]}
        artifact={'id':71,'name':c.PREFIX+'a'*40+'-2','digest':'sha256:'+'c'*64,'created_at':'2026-11-14T10:00:30Z'}
        return c,req,env,job,artifact
    def test_only_trusted_marked_normal_push_runs_the_installed_coordinator(self):
        c,req,env,job,a=self.fixture()
        self.assertTrue(c.program_mode(env,True))
        self.assertTrue(c.program_mode({**env,'GITHUB_REF':'refs/heads/main'},True))
        self.assertFalse(c.program_mode(env,False))
        for key,value in [('GITHUB_EVENT_NAME','pull_request'),('GITHUB_REPOSITORY','fork/repo'),('GITHUB_REF','refs/heads/other'),('GITHUB_ACTIONS','false')]:
            self.assertFalse(c.program_mode({**env,key:value},True))
    def test_actual_job_attempt_is_not_a_caller_pass_flag(self):
        c,req,env,job,a=self.fixture();run={'run_attempt':2,'head_branch':'major/state-contracts'}
        self.assertEqual(c.select_job(req,run,[job],env),job)
        for jobs in [[],[job,job],[{**job,'run_attempt':1}],[{**job,'id':True}],[{**job,'status':'completed'}],[{**job,'run_id':18}]]:
            with self.subTest(jobs=jobs),self.assertRaises(ValueError):c.select_job(req,run,jobs,env)
    def test_same_job_upload_requires_action_outputs_exact_name_digest_and_successful_window(self):
        c,req,env,job,a=self.fixture()
        def check(j,value):return c.validate_early_upload(j,value,source='a'*40,attempt=2,upload_id=71,upload_digest='c'*64)
        check(job,a)
        for mutation in [{'id':72},{'name':c.PREFIX+'a'*40+'-1'},{'digest':'sha256:'+'d'*64},{'created_at':'2026-11-14T09:59:59Z'},{'created_at':'malformed'}]:
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):check(job,{**a,**mutation})
        for key,value in [('status','in_progress'),('conclusion','failure'),('name','other')]:
            bad=copy.deepcopy(job);bad['steps'][0][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):check(bad,a)
    def test_failed_actual_control_admission_prevents_the_original_test_without_fallback(self):
        import coordinate_sandbox_installed as c
        from contextlib import nullcontext
        from types import ModuleType,SimpleNamespace
        c0,req,env,job,artifact=self.fixture()
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);output=root/'out';output.mkdir()
            producer=SimpleNamespace(control_environment=lambda *_a,**_k:nullcontext(),project_modules=lambda *_:nullcontext(),produce=mock.Mock())
            ready=ModuleType('major_readiness');ready.candidate_marker=mock.Mock();ready.blob=mock.Mock(return_value=b'{}')
            ready.collect=mock.Mock(return_value=(req,{'run_attempt':2,'head_branch':'major/state-contracts'},[{**artifact,'id':72}],[job]))
            report=ModuleType('major_qualification_report');report.validate_emitter_environment=mock.Mock();report.authenticated_payload=mock.Mock()
            args=SimpleNamespace(repo=root,payload_root=root/'payload',output_root=output,artifact_id=71,artifact_digest='c'*64)
            with mock.patch.dict(os.environ,{**env,'GITHUB_SHA':'a'*40,'GITHUB_RUN_ID':'17'},clear=True),mock.patch.dict(sys.modules,{'major_readiness':ready,'major_qualification_report':report}),self.assertRaisesRegex(ValueError,'upload action identity'):
                c._run(args,producer,root/'private',{'phase':'authentication'})
            producer.produce.assert_not_called();report.authenticated_payload.assert_not_called()

    def test_public_bootstrap_refuses_mutable_source_before_module_effect(self):
        import coordinate_sandbox_installed as c
        import subprocess,shutil
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw).resolve();script=root/'.github/scripts/retained_archive_cli_observation.py';script.parent.mkdir(parents=True)
            script.write_text("INERT = True\n");marker=root/'.github/integration-candidate.json';marker.write_text('{}')
            git=shutil.which('git');self.assertIsNotNone(git)
            env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','HOME','USERPROFILE')}
            env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0')
            def run(*args):return subprocess.check_output([git,'-C',str(root),*args],env=env,stderr=subprocess.DEVNULL,timeout=10)
            run('init','-q');run('add','.');run('-c','user.name=Inert Unit','-c','user.email=unit@example.invalid','commit','-qm','inert fixture')
            source=run('rev-parse','HEAD').decode().strip();script.write_text("raise AssertionError('must not execute')\n")
            dispatch={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'arbiterForge/codeArbiter','GITHUB_EVENT_NAME':'push','GITHUB_REF':'refs/heads/major/state-contracts','GITHUB_SHA':source,'GITHUB_RUN_ATTEMPT':'1'}
            with mock.patch.dict(os.environ,dispatch),self.assertRaisesRegex(ValueError,'bootstrap source differs'):
                c.main(['stage','--repo',str(root),'--payload-root',str(root/'payload')])
            self.assertFalse((root/'payload').exists());self.assertNotIn('sandbox_control_owner',sys.modules)


class AdapterContracts(unittest.TestCase):
    def test_actual_closed_profile_requires_independent_receipt_and_exact_source(self):
        import sandbox_live_report_profile as a
        with tempfile.TemporaryDirectory() as raw:
            expected,observed,payloads=fixtures.fixture(Path(raw));binding=observed['installed_binding']
            req={k:expected[k] for k in ('source_commit','source_tree','ci_run_id')}
            job={'id':23,'name':JOB,'run_id':17,'status':'in_progress','run_attempt':1};receipt=json.loads(binding['runtime_before']['nixpacks_acquisition']['document_utf8'])
            def admit(value=observed,acquisition=receipt):return a.admit(value,req=req,job_id=23,authenticated_payloads=payloads,repo=Path(raw),producer_job=job,runtime_acquisition=acquisition)
            with mock.patch.object(a.producer,'source_snapshot',return_value=binding['source_before']):
                result=admit();self.assertEqual(result['installed_cells'],['installed:sandbox:docker']);self.assertEqual(result['payload_artifact_ids'],[71])
                for bad in [None,{**receipt,'binary_sha256':'f'*64}]:
                    with self.subTest(receipt=bad),self.assertRaises(ValueError):admit(acquisition=bad)
                bad=copy.deepcopy(observed);bad['installed_binding']['payload']['artifact_id']=72
                with self.assertRaises(ValueError):admit(value=bad)
                bad=copy.deepcopy(observed);bad['tests'][0]['result']='skipped'
                with self.assertRaises(ValueError):admit(value=bad)
            with mock.patch.object(a.producer,'source_snapshot',return_value={'changed':'source'}),self.assertRaises(ValueError):admit()
    def test_wrong_profile_or_attempt_never_labels_source_tests_installed(self):
        import sandbox_live_report_profile as a
        with tempfile.TemporaryDirectory() as raw:
            expected,observed,payloads=fixtures.fixture(Path(raw));req={k:expected[k] for k in ('source_commit','source_tree','ci_run_id')}
            for key,value in [('producer','vitest-json-observer'),('proof_kind','source-test')]:
                bad=copy.deepcopy(observed);bad[key]=value
                with self.assertRaises(ValueError):a.admit(bad,req=req,job_id=23,authenticated_payloads=payloads,repo=Path(raw),producer_job={'id':23,'name':JOB,'run_id':17,'status':'in_progress','run_attempt':1},runtime_acquisition={})
            with self.assertRaises(ValueError):a.admit(observed,req=req,job_id=23,authenticated_payloads=payloads,repo=Path(raw),producer_job={'id':23,'name':JOB,'run_id':17,'status':'in_progress','run_attempt':2},runtime_acquisition={})

class SourceContracts(unittest.TestCase):
    def assert_source_image_prerequisite(self, source, image):
        import re
        steps=re.split(r'(?m)^      - ',source)
        pulls=[step for step in steps if re.search(
            r'(?m)^        run: docker pull '+re.escape(image)+r'\s*$',step)]
        self.assertEqual(len(pulls),1,'Required source job must pull the existing exact bundle image once')
        pull=pulls[0]
        self.assertNotRegex(pull,r'(?m)^        (?:if|continue-on-error):',
                            'Required source image acquisition must fail closed')
        self.assertLess(source.index('Docker preflight (REQUIRED prerequisite'),source.index(pull))
        self.assertLess(source.index(pull),source.index('acquire_nixpacks.py'))
        import shlex
        suites=list(re.finditer(r'(?ms)^      - name: Test \(Docker required - a missing daemon fails the run\)\n(?P<body>.*?)(?=^      - |\Z)',source))
        self.assertEqual(len(suites),1,'exact original required source suite must execute once')
        suite=suites[0];body=suite.group('body')
        self.assertNotRegex(body,r'(?m)^        (?:if|continue-on-error):')
        self.assertEqual(body.count('        run: >-\n'),1)
        argv=shlex.split(' '.join(body.split('        run: >-\n',1)[1].split()))
        self.assertEqual(argv,[
            'python3','-B','../../../.github/scripts/major_qualification_report.py','observe-vitest',
            '--repo','../../..','--execution-cwd','plugins/ca-sandbox/tools',
            '--source-payload','$RUNNER_TEMP/sandbox-source-inputs',
            '--raw-results','$RUNNER_TEMP/ca-sandbox-vitest.json',
            '--output','$RUNNER_TEMP/sandbox-vitest-observation.json','--','npm','test','--',
            '--reporter=default','--reporter=github-actions','--reporter=json','--coverage',
            '--outputFile.json=$RUNNER_TEMP/ca-sandbox-vitest.json'])
        self.assertEqual(source.count('npm test'),1)
        self.assertLess(source.index(pull),suite.start())
        self.assertIn('CA_SANDBOX_REQUIRE_DOCKER: "1"',source)
        preflight=next(step for step in steps if step.startswith('name: Docker preflight (REQUIRED prerequisite'))
        self.assertIn('exit 1',preflight)
        self.assertNotRegex(preflight,r'(?m)^        (?:if|continue-on-error):')
        sentinel='name: Assert every real-container layer executed'
        checks=[step for step in steps if step.startswith(sentinel)]
        self.assertEqual(len(checks),1)
        self.assertIn('run: python3 .github/scripts/check_sandbox_docker_layers.py --sentinel "$CA_SANDBOX_DOCKER_SENTINEL"',checks[0])
        self.assertNotRegex(checks[0],r'(?m)^        (?:if|continue-on-error):')
        self.assertNotIn('|| true',checks[0])
        self.assertLess(suite.start(),source.index(checks[0]))
        return '      - '+pull

    def coverage_step(self, source):
        import re
        steps = re.split(r'(?m)^      - ', source)[1:]
        def one(name):
            matches = [step for step in steps if step.startswith("name: " + name + "\n")]
            self.assertEqual(len(matches), 1, name)
            self.assertNotRegex(matches[0], r'(?m)^        (?:if|continue-on-error):')
            return matches[0]
        self.assertIn("runs-on: ubuntu-latest", source)
        self.assertNotRegex(source, r'\b(?:npm run coverage|npx vitest)\b')
        capture = one("Retain numeric Sandbox coverage summary")
        upload = one("Upload Sandbox coverage evidence")
        self.assertLess(source.index("name: Assert every real-container layer executed"), source.index(capture))
        self.assertLess(source.index(capture), source.index("name: Rebuild sandbox.js"))
        self.assertLess(source.index(capture), source.index(upload))
        self.assertIn("        shell: python\n        run: |\n", capture)
        for line in (
            "uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            "name: sandbox-coverage-${{ github.sha }}-${{ github.run_id }}-${{ github.run_attempt }}",
            "path: ${{ runner.temp }}/sandbox-coverage",
            "if-no-files-found: error", "retention-days: 14", "include-hidden-files: false", "overwrite: false",
        ):
            self.assertIn(line, upload)
        return "\n".join(line[10:] for line in capture.split("        run: |\n", 1)[1].splitlines())

    def test_sandbox_coverage_is_bound_to_the_original_docker_run(self):
        import hashlib
        source, _ = self.source_image_inputs()
        script = self.coverage_step(source)
        config = (HERE.parents[1] / "plugins/ca-sandbox/tools/vitest.config.ts").read_text(encoding="utf8")
        self.assertIn('reporter: ["text-summary", "html", "json-summary"]', config)
        result, evidence, raw, observed = self.run_coverage_step(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(evidence["coverage-summary.json"], raw)
        record = json.loads(evidence["source.json"])
        self.assertEqual(record["checkout_sha"], "a"*40)
        self.assertEqual((record["workflow_run"], record["workflow_attempt"], record["runner_os"]), ("7", "2", "Linux"))
        self.assertEqual(record["coverage_summary_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(record["observation_sha256"], hashlib.sha256(observed).hexdigest())
        self.assertEqual(record["totals"], json.loads(raw)["total"])
        # The caller applies the maturity floor. CI must retain both actual numbers.
        self.assertEqual(record["totals"]["branches"]["pct"], 66.66)

    def run_coverage_step(self, script, change=None):
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            temp = root / "temp"
            temp.mkdir()
            (root / "coverage").mkdir()
            totals = {"lines": {"total": 10, "covered": 8, "pct": 80, "skipped": 0},
                      "branches": {"total": 3, "covered": 2, "pct": 66.66, "skipped": 0}}
            observation = {"producer": "vitest-json-observer", "exit_code": 0, "source_stable": True,
                           "source_commit": "a"*40, "ci_run_id": 7, "argv": ["npm", "test", "--", "--coverage"],
                           "source_input_binding": {"profile": "sandbox-tools-v1"}}
            if change:
                change(totals, observation)
            raw = json.dumps({"total": totals}).encode()
            observed = json.dumps(observation).encode()
            (root / "coverage/coverage-summary.json").write_bytes(raw)
            (temp / "sandbox-vitest-observation.json").write_bytes(observed)
            env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "PATHEXT") if k in os.environ}
            env.update(RUNNER_TEMP=str(temp), GITHUB_SHA="a"*40, GITHUB_RUN_ID="7",
                       GITHUB_RUN_ATTEMPT="2", RUNNER_OS="Linux", CA_SANDBOX_REQUIRE_DOCKER="1")
            outcome = subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=root,
                                     capture_output=True, text=True, timeout=30, env=env)
            evidence = {p.name: p.read_bytes() for p in (temp / "sandbox-coverage").glob("*")}
            return outcome, evidence, raw, observed

    def test_sandbox_coverage_rejects_incomplete_or_mismatched_proof(self):
        source, _ = self.source_image_inputs()
        script = self.coverage_step(source)
        for label, change in {
            "missing-lines": lambda t, o: t.pop("lines"),
            "missing-branches": lambda t, o: t.pop("branches"),
            "empty": lambda t, o: t["lines"].update(total=0),
            "invented-rate": lambda t, o: t["branches"].update(pct=100),
            "inflated-rate": lambda t, o: t["branches"].update(total=10000, covered=6999, pct=70),
            "boolean": lambda t, o: t["lines"].update(covered=True),
            "non-finite": lambda t, o: t["lines"].update(pct=float("nan")),
            "other-run": lambda t, o: o.update(ci_run_id=8),
            "other-commit": lambda t, o: o.update(source_commit="b"*40),
            "other-tree": lambda t, o: o["source_input_binding"].update(profile="pi-tools-v1"),
            "not-measured": lambda t, o: o["argv"].remove("--coverage"),
            "argument-string": lambda t, o: o.update(argv="npm test -- --coverage"),
            "different-tool": lambda t, o: o.update(argv=["other", *o["argv"][1:]]),
            "invalid-exit-code": lambda t, o: o.update(exit_code=False),
            "skipped-branches": lambda t, o: t["branches"].update(skipped=1),
            "unstable-source": lambda t, o: o.update(source_stable=False),
            "failed-run": lambda t, o: o.update(exit_code=1),
        }.items():
            with self.subTest(change=label):
                result, evidence, _, _ = self.run_coverage_step(script, change)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(evidence)

    def test_coverage_transport_rejects_missing_or_skippable_steps(self):
        source, _ = self.source_image_inputs()
        self.coverage_step(source)
        upload = "name: Upload Sandbox coverage evidence"
        capture = "name: Retain numeric Sandbox coverage summary"
        for label, candidate in {
            "capture": source.replace(capture, "name: Missing"),
            "upload": source.replace(upload, "name: Missing"),
            "skipped": source.replace(capture, capture + "\n        if: false"),
            "ignored": source.replace(upload, upload + "\n        continue-on-error: true"),
            "duplicated": source + "\n      - " + upload + "\n",
            "replay": source + "\n      - run: npm run coverage\n",
            "wrong-report": source.replace("/sandbox-coverage\n", "/other\n"),
            "other-attempt": source.replace("sandbox-coverage-${{ github.sha }}-${{ github.run_id }}-${{ github.run_attempt }}",
                                              "sandbox-coverage-${{ github.sha }}"),
        }.items():
            with self.subTest(mutation=label), self.assertRaises(AssertionError):
                self.coverage_step(candidate)

    def source_image_inputs(self):
        import re
        from test_ci_impact import workflow_jobs
        from _sandbox_docker_profile import IMAGE
        root=HERE.parents[1]
        build=(root/'plugins/ca-sandbox/tools/build.ts').read_text(encoding='utf8')
        pin=re.search(r'export const FALLBACK_BASE_IMAGE\s*=\s*"([^"]+)"',build)
        self.assertIsNotNone(pin)
        self.assertEqual(pin.group(1),IMAGE)
        workflow=(root/'.github/workflows/ci.yml').read_text(encoding='utf8')
        return workflow_jobs(workflow)['ca-sandbox-tools'],IMAGE

    def test_source_job_requires_existing_pinned_bundle_image_before_original_suite(self):
        source,image=self.source_image_inputs()
        self.assert_source_image_prerequisite(source,image)

    def test_source_image_prerequisite_rejects_missing_wrong_late_or_optional_pull(self):
        source,image=self.source_image_inputs()
        pull=self.assert_source_image_prerequisite(source,image)
        mutations={
            'missing':source.replace(pull,'',1),
            'wrong-pin':source.replace('docker pull '+image,'docker pull node:20-slim@sha256:'+'0'*64,1),
            'late':source.replace(pull,'',1)+pull,
            'optional':source.replace(pull,pull.replace('        run:',"        if: false\n        run:",1),1),
            'ignored-failure':source.replace(pull,pull.replace('        run:',"        continue-on-error: true\n        run:",1),1),
            'unknown-wrapper':source.replace('major_qualification_report.py observe-vitest','major_qualification_report.py other',1),
            'filtered-suite':source.replace('npm test --','npm test -- cli.test.ts',1),
            'coverage-not-collected':source.replace('--coverage', '', 1),
            'coverage-twice':source.replace('--coverage', '--coverage --coverage', 1),
            'coverage-exclusion':source.replace('--coverage', '--coverage --coverage.exclude=*.ts', 1),
            'suppressed-suite':source.replace('--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json"','--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json" || true',1),
            'skipped-suite':source.replace('      - name: Test (Docker required - a missing daemon fails the run)\n','      - name: Test (Docker required - a missing daemon fails the run)\n        if: false\n',1),
            'missing-suite':source.replace('name: Test (Docker required - a missing daemon fails the run)','name: removed source suite',1),
            'wrong-cwd':source.replace('--execution-cwd plugins/ca-sandbox/tools','--execution-cwd other',1),
            'wrong-output':source.replace('--output "$RUNNER_TEMP/sandbox-vitest-observation.json"','--output "$RUNNER_TEMP/other.json"',1),
            'optional-docker':source.replace('CA_SANDBOX_REQUIRE_DOCKER: "1"','CA_SANDBOX_REQUIRE_DOCKER: "0"',1),
            'preflight-no-failure':source.replace('exit 1','echo unavailable',1),
            'missing-sentinel':source.replace('name: Assert every real-container layer executed','name: removed sentinel',1),
            'optional-sentinel':source.replace('name: Assert every real-container layer executed\n','name: Assert every real-container layer executed\n        if: false\n',1),
        }
        for name,changed in mutations.items():
            self.assertNotEqual(changed,source,name+' fixture must change the source')
            with self.subTest(mutation=name),self.assertRaises(AssertionError):
                self.assert_source_image_prerequisite(changed,image)

    def test_required_source_lane_remains_and_new_job_is_trusted_readonly_single_run(self):
        from test_ci_impact import workflow_jobs,paths_filter,aggregate_required_results
        root=HERE.parents[1];text=(root/'.github/workflows/ci.yml').read_text(encoding='utf8');jobs=workflow_jobs(text)
        source=jobs['ca-sandbox-tools'];installed=jobs['sandbox-installed-package']
        self.assertIn('npm test -- --reporter=default --reporter=github-actions --reporter=json',source)
        self.assertIn('Assert every real-container layer executed',source)
        self.assertIn('python3 -B .github/scripts/test_sandbox_ci_wiring.py',source)
        self.assertNotIn('sandbox-installed-package',aggregate_required_results(text))
        self.assertNotIn('continue-on-error:',installed);self.assertIn("github.event_name == 'push'",installed)
        self.assertIn("github.ref == 'refs/heads/major/state-contracts'",installed)
        self.assertIn('persist-credentials: false',installed);self.assertIn('actions: read',installed);self.assertIn('contents: read',installed)
        self.assertIn('artifact-sandbox-plugin-${{ github.sha }}-${{ github.run_attempt }}',installed)
        self.assertIn('include-hidden-files: true',installed);self.assertIn('if-no-files-found: error',installed)
        self.assertEqual(installed.count('coordinate_sandbox_installed.py observe'),1)
        self.assertEqual(installed.count('acquire_nixpacks.py'),1)
        self.assertNotIn('npm test',installed)
        self.assertNotIn('CA_SANDBOX_DOCKER_SENTINEL:',installed)  # producer owns its private sentinel
        self.assertIn('docker pull node:20-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0',installed)
        for name in ['coordinate_sandbox_installed.py','sandbox_live_report_profile.py','test_sandbox_ci_wiring.py','observe_sandbox_installed_docker.py','_sandbox_docker_profile.py','test_observe_sandbox_installed_docker.py','major_qualification_report.py','acquire_nixpacks.py']:
            self.assertIn('.github/scripts/'+name,paths_filter(text,'ca-sandbox'))
    def test_policy_selection_targets_only_one_sandbox_cell_and_three_original_names(self):
        root=HERE.parents[1];policy=json.loads((root/'.github/major-qualification-policy.json').read_bytes());selections=json.loads((root/'.github/major-test-selections.json').read_bytes())
        self.assertEqual(policy['cell_job_bindings']['installed:sandbox:docker'],JOB)
        group=[g for g in selections['groups'] if g['id']=='sandbox-installed-docker'];self.assertEqual(len(group),1)
        self.assertEqual(group[0]['cells'],['installed:sandbox:docker']);self.assertEqual(group[0]['selectors'],['vitest:plugins/ca-sandbox/tools/installed-bundle.test.ts:'+name for name in fixtures.NAMES])
        self.assertEqual(group[0]['payload_name'],'artifact-sandbox-plugin-{source_commit}-{run_attempt}')

if __name__=='__main__':unittest.main()
