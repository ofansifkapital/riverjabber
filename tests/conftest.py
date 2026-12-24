import pytest

from .fake_riverctl import new_person
from .stand_in import Gateway


TESTS_PER_GATEWAY = 10


@pytest.fixture(scope="module")
def gateways():
    """The gateways of one file so far, each with the number of tests that used it."""
    used = []
    yield used
    if used:
        used[-1][0].stop()


@pytest.fixture
def shared_gateway(gateways, tmp_path_factory):
    """A gateway for a few tests: it keeps looking at the room of each, which adds up."""
    if not gateways or gateways[-1][1] == TESTS_PER_GATEWAY:
        if gateways:
            gateways[-1][0].stop()
        gateways.append([Gateway(tmp_path_factory.mktemp("gateway")), 0])
    gateways[-1][1] += 1
    return gateways[-1][0]


@pytest.fixture
def alice(shared_gateway):
    return shared_gateway.client("alice")


@pytest.fixture
def river(shared_gateway):
    """A new River room owned by bob, with carol in it."""
    room = shared_gateway.new_river_room()
    room.carol = new_person("carol")
    room.join(room.carol)
    return room


@pytest.fixture
def room(alice, river):
    """The same room, after alice joined and entered it."""
    room = alice.join(river)
    room.settle()
    return room


@pytest.fixture
def own_gateway(tmp_path):
    """A gateway for one test, which may restart it."""
    gateway = Gateway(tmp_path)
    yield gateway
    gateway.stop()
