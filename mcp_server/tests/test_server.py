"""Unit tests for mcp_server/server.py's tool functions.

Plain pytest, not Django's test runner — this package has nothing to do
with the Django app (see server.py's module docstring), so it's run
separately: `pytest mcp_server/tests/` from the repo root, after
`pip install -r mcp_server/requirements.txt`.
"""
from unittest.mock import Mock, patch

import pytest

from mcp_server import server


def _mock_response(json_data, status_code=200, ok=True):
    response = Mock()
    response.ok = ok
    response.status_code = status_code
    response.json.return_value = json_data
    response.content = b'{}'
    response.text = str(json_data)
    return response


class TestGetRates:

    @patch('mcp_server.server.requests.get')
    def test_no_base_omits_param(self, mock_get):
        mock_get.return_value = _mock_response({'base': 'IDR', 'rates': {}})
        server.get_rates()
        mock_get.assert_called_once_with(
            f'{server.BASE_URL}/api/v1/rates/', params=None, headers={}, timeout=10
        )

    @patch('mcp_server.server.requests.get')
    def test_base_passed_through(self, mock_get):
        mock_get.return_value = _mock_response({'base': 'USD', 'rates': {}})
        server.get_rates(base='USD')
        mock_get.assert_called_once_with(
            f'{server.BASE_URL}/api/v1/rates/', params={'base': 'USD'}, headers={}, timeout=10
        )

    @patch('mcp_server.server.requests.get')
    def test_returns_parsed_json(self, mock_get):
        mock_get.return_value = _mock_response({'base': 'IDR', 'rates': {'USD': 0.00006}})
        result = server.get_rates()
        assert result == {'base': 'IDR', 'rates': {'USD': 0.00006}}


class TestConvert:

    @patch('mcp_server.server.requests.get')
    def test_builds_from_to_amount_params(self, mock_get):
        mock_get.return_value = _mock_response({'result': 1786219.0})
        server.convert('USD', 'IDR', 100)
        mock_get.assert_called_once_with(
            f'{server.BASE_URL}/api/v1/convert/',
            params={'from': 'USD', 'to': 'IDR', 'amount': 100},
            headers={}, timeout=10,
        )

    @patch('mcp_server.server.requests.get')
    def test_amount_defaults_to_one(self, mock_get):
        mock_get.return_value = _mock_response({'result': 17862.19})
        server.convert('USD', 'IDR')
        assert mock_get.call_args.kwargs['params']['amount'] == 1.0


class TestGetHistory:

    @patch('mcp_server.server.requests.get')
    def test_required_params_only(self, mock_get):
        mock_get.return_value = _mock_response({'data': []})
        server.get_history(target='IDR')
        mock_get.assert_called_once_with(
            f'{server.BASE_URL}/api/v1/rates/history/',
            params={'target': 'IDR', 'base': 'USD'}, headers={}, timeout=10,
        )

    @patch('mcp_server.server.requests.get')
    def test_optional_dates_included_when_given(self, mock_get):
        mock_get.return_value = _mock_response({'data': []})
        server.get_history(target='IDR', base='EUR', date_from='2026-07-01', date_to='2026-08-01')
        params = mock_get.call_args.kwargs['params']
        assert params == {'target': 'IDR', 'base': 'EUR', 'from': '2026-07-01', 'to': '2026-08-01'}


class TestGetFluctuation:

    @patch('mcp_server.server.requests.get')
    def test_required_params_only(self, mock_get):
        mock_get.return_value = _mock_response({'change': None})
        server.get_fluctuation(target='IDR')
        mock_get.assert_called_once_with(
            f'{server.BASE_URL}/api/v1/rates/fluctuation/',
            params={'target': 'IDR', 'base': 'USD'}, headers={}, timeout=10,
        )

    @patch('mcp_server.server.requests.get')
    def test_optional_dates_included_when_given(self, mock_get):
        mock_get.return_value = _mock_response({'change': 62.19})
        server.get_fluctuation(target='IDR', date_from='2026-07-01', date_to='2026-08-01')
        params = mock_get.call_args.kwargs['params']
        assert params['from'] == '2026-07-01'
        assert params['to'] == '2026-08-01'


class TestAuthHeader:

    @patch('mcp_server.server.requests.get')
    def test_api_key_included_when_set(self, mock_get):
        mock_get.return_value = _mock_response({'rates': {}})
        with patch.object(server, 'API_KEY', 'test-key-123'):
            server.get_rates()
        assert mock_get.call_args.kwargs['headers'] == {'X-API-Key': 'test-key-123'}

    @patch('mcp_server.server.requests.get')
    def test_no_header_when_key_unset(self, mock_get):
        mock_get.return_value = _mock_response({'rates': {}})
        with patch.object(server, 'API_KEY', None):
            server.get_rates()
        assert mock_get.call_args.kwargs['headers'] == {}


class TestErrorHandling:

    @patch('mcp_server.server.requests.get')
    def test_non_ok_response_raises_with_api_error_detail(self, mock_get):
        mock_get.return_value = _mock_response(
            {'error': 'Currency XXX not supported'}, status_code=400, ok=False
        )
        with pytest.raises(ValueError, match='Currency XXX not supported'):
            server.convert('USD', 'XXX')

    @patch('mcp_server.server.requests.get')
    def test_error_status_code_included_in_message(self, mock_get):
        mock_get.return_value = _mock_response({'error': 'boom'}, status_code=429, ok=False)
        with pytest.raises(ValueError, match='429'):
            server.get_rates()

    @patch('mcp_server.server.requests.get')
    def test_empty_body_error_falls_back_to_reason(self, mock_get):
        response = _mock_response({}, status_code=500, ok=False)
        response.content = b''
        response.reason = 'Internal Server Error'
        mock_get.return_value = response
        with pytest.raises(ValueError, match='Internal Server Error'):
            server.get_rates()

    @patch('mcp_server.server.requests.get')
    def test_drf_detail_key_used_when_no_error_key(self, mock_get):
        # DRF's own built-in responses (throttling, auth failures) use
        # {"detail": "..."} rather than our views' {"error": "..."}.
        mock_get.return_value = _mock_response(
            {'detail': 'Request was throttled. Expected available in 1996 seconds.'},
            status_code=429, ok=False,
        )
        with pytest.raises(ValueError, match='Request was throttled'):
            server.get_rates()

    @patch('mcp_server.server.requests.get')
    def test_non_json_body_falls_back_to_raw_text(self, mock_get):
        response = _mock_response({}, status_code=502, ok=False)
        response.json.side_effect = ValueError('not JSON')
        response.text = '<html>Bad Gateway</html>'
        mock_get.return_value = response
        with pytest.raises(ValueError, match='Bad Gateway'):
            server.get_rates()
