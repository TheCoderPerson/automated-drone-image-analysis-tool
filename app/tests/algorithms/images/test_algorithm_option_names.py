"""Every image algorithm lists its option names in algorithms.conf.

The batch command line checks ``--option NAME=VALUE`` against these lists so a
misspelled name is refused instead of silently ignored (the run would go
ahead on the default the user meant to change). A list that misses a real
option would refuse a valid command, so the tests below derive the names
from the code itself: whatever a controller produces, and whatever a service
reads, must be listed. They walk the registry, so a new algorithm is covered
the day it is added.
"""

import glob
import json
import os
import re

import pytest

from core.services.ConfigService import ConfigService

APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
CONFIG_PATH = os.path.join(APP_DIR, 'algorithms.conf')

# options['name'] and options.get('name' in service code.
OPTION_READ = re.compile(r"""options(?:\.get\(|\[)\s*['"]([A-Za-z_0-9]+)['"]""")


def _image_algorithms():
    with open(CONFIG_PATH, encoding='utf-8') as handle:
        return json.load(handle)['algorithms']


ALGORITHMS = _image_algorithms()


def test_the_registry_was_actually_read():
    """A silently empty parametrisation would make every case below vacuous."""
    assert len(ALGORITHMS) >= 9


@pytest.mark.parametrize('algorithm', ALGORITHMS, ids=lambda a: a['name'])
def test_option_names_are_listed(algorithm):
    names = algorithm.get('option_names')
    assert isinstance(names, list) and names, f"{algorithm['name']} has no option_names"
    assert all(isinstance(name, str) and name for name in names)
    assert len(names) == len(set(names)), "option_names has duplicates"


@pytest.mark.parametrize('algorithm', ALGORITHMS, ids=lambda a: a['name'])
@pytest.mark.parametrize('key', ['controller', 'wizard_controller'])
def test_every_option_a_controller_produces_is_listed(qapp, algorithm, key):
    """Options saved by the GUI must be accepted back on the command line."""
    controller = ConfigService.resolve_image_algorithm_class(algorithm, key)(algorithm, 'dark')
    try:
        produced = set(controller.get_options())
    finally:
        controller.deleteLater()

    missing = produced - set(algorithm['option_names'])
    assert not missing, f"{algorithm['name']} {key} produces options not in option_names: {sorted(missing)}"


@pytest.mark.parametrize('algorithm', ALGORITHMS, ids=lambda a: a['name'])
def test_every_option_a_service_reads_is_listed(algorithm):
    """Advanced options no screen exposes are still options a run can set."""
    service_dir = os.path.join(APP_DIR, 'algorithms', 'images', algorithm['name'], 'services')
    read = set()
    for path in glob.glob(os.path.join(service_dir, '*.py')):
        with open(path, encoding='utf-8') as handle:
            read |= set(OPTION_READ.findall(handle.read()))
    assert read, f"found no option reads under {service_dir}; has the code layout changed?"

    missing = read - set(algorithm['option_names'])
    assert not missing, f"{algorithm['name']} services read options not in option_names: {sorted(missing)}"


def test_streaming_algorithms_are_not_checked():
    """Batch mode is image-only; streaming entries keep their own metadata."""
    with open(CONFIG_PATH, encoding='utf-8') as handle:
        streaming = json.load(handle)['streaming_algorithms']
    assert all('option_names' not in algorithm for algorithm in streaming)
