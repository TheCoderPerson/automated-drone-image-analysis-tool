"""CalTopoAPIMapDialog: "Update Credentials" validates before it saves, and
the export can read back the credentials behind the list on screen."""

from unittest.mock import MagicMock, patch

import pytest

from core.views.images.viewer.dialogs.CalTopoAPIMapDialog import CalTopoAPIMapDialog

MODULE = 'core.views.images.viewer.dialogs.CalTopoAPIMapDialog'

OLD = ('TEAM1', 'CRED1', 'SECRET1')
NEW = ('TEAM2', 'CRED2', 'SECRET2')
NEW_ACCOUNT = {'team_id': 'TEAM2', 'state': {'features': []}}


@pytest.fixture
def dialog(qtbot):
    helper = MagicMock()
    helper.get_credentials.return_value = OLD
    api_service = MagicMock()
    dlg = CalTopoAPIMapDialog(None, account_data={'team_id': 'TEAM1', 'state': {'features': []}},
                              credential_helper=helper, api_service=api_service, credentials=OLD)
    qtbot.addWidget(dlg)
    return dlg


def _update(dialog, entered=NEW):
    with patch(f'{MODULE}.CalTopoCredentialDialog') as mock_cred_dialog, \
            patch(f'{MODULE}.QMessageBox') as mock_box:
        mock_cred_dialog.Accepted = 1
        mock_cred_dialog.return_value.exec.return_value = 1
        mock_cred_dialog.return_value.get_credentials.return_value = entered
        dialog.on_update_credentials_clicked()
    return mock_cred_dialog, mock_box


def test_reports_the_credentials_it_was_opened_with(dialog):
    assert dialog.get_credentials() == OLD


def test_accepted_credentials_are_saved_and_become_the_dialogs(dialog):
    dialog.api_service.get_account_data.return_value = (True, NEW_ACCOUNT)
    _, mock_box = _update(dialog)

    dialog.credential_helper.save_credentials.assert_called_once_with(*NEW)
    assert dialog.get_credentials() == NEW
    assert dialog.account_data == NEW_ACCOUNT
    mock_box.information.assert_called_once()


def test_rejected_credentials_are_not_saved(dialog):
    """Saving before checking replaced working credentials with a typo."""
    dialog.api_service.get_account_data.return_value = (False, None)
    _, mock_box = _update(dialog)

    dialog.credential_helper.save_credentials.assert_not_called()
    assert dialog.get_credentials() == OLD
    assert "were not saved" in mock_box.warning.call_args[0][2]


def test_a_failed_request_saves_nothing(dialog):
    dialog.api_service.get_account_data.side_effect = OSError("network down")
    _, mock_box = _update(dialog)

    dialog.credential_helper.save_credentials.assert_not_called()
    assert dialog.get_credentials() == OLD
    mock_box.critical.assert_called_once()


def test_the_old_selection_is_cleared_with_the_old_list(dialog):
    dialog.selected_map = {'type': 'map', 'id': 'OLD_MAP'}
    dialog.select_button.setEnabled(True)
    dialog.api_service.get_account_data.return_value = (True, NEW_ACCOUNT)
    _update(dialog)

    assert dialog.selected_map is None
    assert not dialog.select_button.isEnabled()


def test_the_credential_prompt_is_prefilled_with_the_current_credentials(dialog):
    dialog.api_service.get_account_data.return_value = (False, None)
    mock_cred_dialog, _ = _update(dialog)
    assert mock_cred_dialog.call_args.kwargs['existing_credentials'] == OLD


def test_clear_stored_login_deletes_the_browser_profile_cookies():
    """Signing out has to reach the embedded browser's persisted login too."""
    from core.views.images.viewer.dialogs.CalTopoAuthDialog import CalTopoAuthDialog
    profile = MagicMock()
    CalTopoAuthDialog._disk_cookies = {('SESSION', 'caltopo.com', '/'): {'value': 'x'}}
    try:
        with patch.object(CalTopoAuthDialog, '_get_shared_profile', return_value=profile):
            CalTopoAuthDialog.clear_stored_login()
        profile.cookieStore.return_value.deleteAllCookies.assert_called_once()
        assert CalTopoAuthDialog._disk_cookies == {}
    finally:
        CalTopoAuthDialog._disk_cookies = {}


SESSION_ONLY = "remembered only until ADIAT is closed"


@pytest.mark.parametrize("remembered", [True, False])
def test_updated_credentials_say_when_they_last_only_this_session(dialog, remembered):
    """With no system credential store the secret is gone after a restart;
    the confirmation says so, as the export's own credential prompt does."""
    dialog.api_service.get_account_data.return_value = (True, NEW_ACCOUNT)
    dialog.credential_helper.save_credentials.return_value = remembered
    _, mock_box = _update(dialog)

    text = mock_box.information.call_args[0][2]
    assert text.startswith("Credentials have been updated and the map list has been refreshed.")
    assert (SESSION_ONLY in text) is not remembered


@pytest.mark.parametrize("remembered", [True, False])
def test_unchecked_update_also_says_when_credentials_last_only_this_session(dialog, remembered):
    dialog.api_service = None
    dialog.credential_helper.save_credentials.return_value = remembered
    _, mock_box = _update(dialog)

    dialog.credential_helper.save_credentials.assert_called_once_with(*NEW)
    assert (SESSION_ONLY in mock_box.information.call_args[0][2]) is not remembered
