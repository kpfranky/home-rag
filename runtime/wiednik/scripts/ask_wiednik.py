"""Wiednik: local RAG pipeline followed by a separately audited presentation."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import ask
from wiednik_language import LANGUAGES, language
from wiednik_presentation import present


def run(args, root=None):
    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    profile_path = ask.within(root, args.profile)
    profile_raw = profile_path.read_bytes()
    profile = json.loads(profile_raw)
    answer_language = language(args.answer_language)
    if profile.get('schema_name') != 'wiednik-document-profile' or profile.get('schema_version') != 1:
        raise ValueError('Invalid Wiednik document profile')
    if bool(args.question) == bool(args.saved_run):
        raise ValueError('Provide a question OR --saved-run')
    output = ask.within(root, args.output_dir)
    if output.exists():
        raise ValueError('New output directory required')
    if args.saved_run:
        pipeline = ask.within(root, args.saved_run)
    else:
        pipeline = output/'pipeline'
        from wiednik_presentation import sha
        index = ask.within(root, profile['index_dir'])/'embeddings.jsonl'
        if sha(index.read_bytes()) != profile['index_sha256']:
            raise ValueError('Live demo index differs from pinned profile')
        command = [sys.executable, str(root/'scripts/ask.py'),
            '--index-dir', str(ask.within(root, profile['index_dir'])),
            '--output-dir', str(pipeline), '--assessment-prompt', 'compact',
            '--native-evidence-policy', '--wiednik-profile', str(profile_path),
            '--answer-language', answer_language, '--model', args.model,
            '--think', 'false', '--top-k', '8', '--', args.question]
        completed = subprocess.run(command, cwd=root, capture_output=True, text=True)
        if completed.returncode:
            print('Pipeline did not complete; inspect:', pipeline)
            raise ValueError('Wiednik presentation not generated; original pipeline diagnostics retained')
    answer_file = pipeline/'answer.json'
    assessment_file = pipeline/'assessment.json'
    answer_raw, assessment_raw = answer_file.read_bytes(), assessment_file.read_bytes()
    result = present(answer_raw, assessment_raw, profile, answer_language)
    if answer_file.read_bytes() != answer_raw or assessment_file.read_bytes() != assessment_raw:
        raise ValueError('Saved pipeline changed during rendering')
    result['profile_path'] = str(profile_path.relative_to(root))
    from wiednik_presentation import sha
    if profile_path.read_bytes() != profile_raw:
        raise ValueError('Document profile changed during rendering')
    result['profile_sha256'] = sha(profile_raw)
    result['pipeline_path'] = str(pipeline.relative_to(root))
    output.mkdir(parents=True, exist_ok=not bool(args.saved_run))
    ask.write(output/'answer.json', result)
    (output/'answer.md').write_text(result['rendered_answer']+'\n', encoding='utf-8')
    print(result['rendered_answer'])
    print('\nPresentation status:', result['status'])
    print('Saved:', output)
    return result


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('question', nargs='?')
    p.add_argument('--saved-run', type=Path, help='Render saved answer/assessment offline')
    p.add_argument('--profile', type=Path, default=Path('config/demo/wiednik_pl/eca_2023_28.json'))
    p.add_argument('--answer-language', choices=LANGUAGES, default='pl')
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--model', default='qwen3.5:4b')
    return p


if __name__ == '__main__':
    try:
        run(parser().parse_args())
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise SystemExit(str(error))
