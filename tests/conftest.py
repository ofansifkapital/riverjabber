import pytest

from .fake_riverctl import new_person
from .stand_in import Gateway


@pytest.fixture(scope="module")
def shared_gateway(tmp_path_factory):
    gateway = Gateway(tmp_path_factory.mktemp("gateway"))
    yield gateway
    gateway.stop()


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
