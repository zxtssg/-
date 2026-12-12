from test_game import create, role, post, get
import forensics


def test_stft_experiment_source_and_telemetry_work_with_locator_branch():
    code, token = create()
    role(code, token, 'listener')
    payload = {'start': 0, 'end': 1, 'method': 'right', 'audio_id': 'stft-121', 'n_fft': 512, 'hop_length': 128}
    response = post(f'/rooms/{code}/analysis', payload, token)
    assert response.status_code == 200, response.text
    task = response.json()
    assert forensics.run_once()
    done = get(f'/rooms/{code}/analysis/{task["id"]}', token).json()
    assert done['status'] == 'succeeded', done.get('error')
    assert done['result']['telemetry']['audio_id'] == 'stft-121'
    assert done['result']['n_fft'] == 512
    assert done['result']['hop_length'] == 128


def test_experiment_audio_and_demo_cannot_be_combined():
    code, token = create()
    role(code, token, 'listener')
    response = post(f'/rooms/{code}/analysis', {'start': 0, 'end': 1, 'method': 'right', 'audio_id': 'stft-121', 'sample': 'demo_signal'}, token)
    assert response.status_code == 422
