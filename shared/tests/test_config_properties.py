"""Property-based tests for configuration management.

Feature: modular-birdnet
Properties 28, 29, 30: Configuration parsing, env var substitution, invalid config errors
Validates: Requirements 7.1, 7.2, 7.6
"""

import os
import string
import textwrap

import pytest
import yaml
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from birdnet_shared.config import (
    ConfigError,
    DecoderConfig,
    ListenerConfig,
    load_config,
    substitute_env_vars,
)


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Strategy for valid environment variable names (letters, digits, underscores, starting with letter)
env_var_name_st = st.from_regex(r"[A-Z][A-Z0-9_]{0,19}", fullmatch=True)

# Strategy for environment variable values (printable, no newlines)
env_var_value_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P", "Z"), blacklist_characters="\n\r"),
    min_size=1,
    max_size=50,
)

# Strategy for non-empty identifiers (used for listener id, location, etc.)
identifier_st = st.text(
    alphabet=string.ascii_letters + string.digits + "-_",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

# Strategy for valid port numbers
port_st = st.integers(min_value=1, max_value=65535)

# Strategy for valid sample rates
sample_rate_st = st.sampled_from([8000, 16000, 22050, 44100, 48000, 96000])

# Strategy for valid channels
channels_st = st.sampled_from([1, 2])

# Strategy for positive floats
positive_float_st = st.floats(min_value=0.01, max_value=1000.0, allow_nan=False, allow_infinity=False)

# Strategy for confidence thresholds
confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)


# ---------------------------------------------------------------------------
# Composite strategies for valid config dicts
# ---------------------------------------------------------------------------


@st.composite
def listener_config_dict_st(draw):
    """Generate a valid listener configuration dictionary."""
    return {
        "listener": {
            "id": draw(identifier_st),
            "location": draw(identifier_st),
            "audio": {
                "device_index": draw(st.integers(min_value=0, max_value=10)),
                "sample_rate": draw(sample_rate_st),
                "channels": draw(channels_st),
                "chunk_duration_seconds": draw(positive_float_st),
                "format": "int16",
            },
        },
        "message_queue": {
            "type": "redis",
            "host": "localhost",
            "port": draw(port_st),
            "queue_name": draw(identifier_st),
        },
        "storage": {
            "buffer_path": "/data/buffer",
            "max_buffer_size_mb": draw(st.integers(min_value=1, max_value=10000)),
        },
        "api": {
            "backend_url": "http://localhost:8000",
            "registration_interval_seconds": draw(st.integers(min_value=1, max_value=3600)),
        },
        "streaming": {
            "enabled": draw(st.booleans()),
            "port": draw(port_st),
            "format": "opus",
        },
    }


@st.composite
def decoder_config_dict_st(draw):
    """Generate a valid decoder configuration dictionary."""
    return {
        "decoder": {
            "id": draw(identifier_st),
            "model": {
                "path": "/models/model.tflite",
                "labels_path": "/models/labels.txt",
            },
            "detection": {
                "confidence_threshold": draw(confidence_st),
                "overlap_seconds": draw(
                    st.floats(min_value=0.0, max_value=10.0, allow_nan=False, allow_infinity=False)
                ),
                "sensitivity": draw(
                    st.floats(min_value=0.01, max_value=10.0, allow_nan=False, allow_infinity=False)
                ),
            },
        },
        "message_queue": {
            "type": "redis",
            "host": "localhost",
            "port": draw(port_st),
            "queue_name": draw(identifier_st),
            "consumer_group": draw(identifier_st),
            "prefetch_count": draw(st.integers(min_value=1, max_value=100)),
        },
        "api": {
            "backend_url": "http://localhost:8000",
        },
        "storage": {
            "clips_path": "/data/clips",
            "clip_padding_seconds": draw(
                st.floats(min_value=0.0, max_value=30.0, allow_nan=False, allow_infinity=False)
            ),
            "clip_format": draw(st.sampled_from(["wav", "mp3", "flac"])),
        },
        "processing": {
            "max_workers": draw(st.integers(min_value=1, max_value=32)),
            "batch_size": draw(st.integers(min_value=1, max_value=64)),
        },
    }


# ---------------------------------------------------------------------------
# Property 28: YAML configuration parsing
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(config_dict=listener_config_dict_st())
def test_yaml_config_parsing_listener(config_dict: dict, tmp_path_factory) -> None:
    """Property 28: YAML configuration parsing (Listener).

    For any valid YAML configuration file, the system should parse it
    without errors and apply all settings.

    Feature: modular-birdnet, Property 28: YAML configuration parsing
    **Validates: Requirements 7.1**
    """
    tmp_path = tmp_path_factory.mktemp("config")
    cfg_file = tmp_path / "listener.yaml"
    cfg_file.write_text(yaml.dump(config_dict, default_flow_style=False))

    config = load_config(str(cfg_file), ListenerConfig)

    # Verify all values from the dict are applied to the parsed config
    assert config.listener.id == config_dict["listener"]["id"]
    assert config.listener.location == config_dict["listener"]["location"]
    assert config.listener.audio.sample_rate == config_dict["listener"]["audio"]["sample_rate"]
    assert config.listener.audio.channels == config_dict["listener"]["audio"]["channels"]
    assert config.listener.audio.device_index == config_dict["listener"]["audio"]["device_index"]
    assert config.message_queue.port == config_dict["message_queue"]["port"]
    assert config.message_queue.queue_name == config_dict["message_queue"]["queue_name"]
    assert config.storage.max_buffer_size_mb == config_dict["storage"]["max_buffer_size_mb"]
    assert config.streaming.enabled == config_dict["streaming"]["enabled"]
    assert config.streaming.port == config_dict["streaming"]["port"]


@pytest.mark.property_test
@settings(max_examples=100)
@given(config_dict=decoder_config_dict_st())
def test_yaml_config_parsing_decoder(config_dict: dict, tmp_path_factory) -> None:
    """Property 28: YAML configuration parsing (Decoder).

    For any valid decoder YAML configuration file, the system should parse it
    without errors and apply all settings.

    Feature: modular-birdnet, Property 28: YAML configuration parsing
    **Validates: Requirements 7.1**
    """
    tmp_path = tmp_path_factory.mktemp("config")
    cfg_file = tmp_path / "decoder.yaml"
    cfg_file.write_text(yaml.dump(config_dict, default_flow_style=False))

    config = load_config(str(cfg_file), DecoderConfig)

    assert config.decoder.id == config_dict["decoder"]["id"]
    assert config.decoder.detection.confidence_threshold == pytest.approx(
        config_dict["decoder"]["detection"]["confidence_threshold"]
    )
    assert config.processing.max_workers == config_dict["processing"]["max_workers"]
    assert config.processing.batch_size == config_dict["processing"]["batch_size"]
    assert config.storage.clip_format == config_dict["storage"]["clip_format"]
    assert config.message_queue.port == config_dict["message_queue"]["port"]


# ---------------------------------------------------------------------------
# Property 29: Environment variable substitution
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(var_name=env_var_name_st, var_value=env_var_value_st)
def test_env_var_substitution(var_name: str, var_value: str) -> None:
    """Property 29: Environment variable substitution.

    For any configuration value with ${VAR_NAME} syntax, it should be
    replaced with the environment variable's value.

    Feature: modular-birdnet, Property 29: Environment variable substitution
    **Validates: Requirements 7.2**
    """
    # Ensure the var name doesn't collide with real env vars that matter
    assume(var_name not in ("PATH", "HOME", "USER", "SHELL"))

    old_value = os.environ.get(var_name)
    try:
        os.environ[var_name] = var_value
        result = substitute_env_vars(f"${{{var_name}}}")
        assert result == var_value
    finally:
        if old_value is not None:
            os.environ[var_name] = old_value
        else:
            os.environ.pop(var_name, None)


@pytest.mark.property_test
@settings(max_examples=100)
@given(var_name=env_var_name_st, var_value=env_var_value_st, default=env_var_value_st)
def test_env_var_substitution_default_ignored_when_set(
    var_name: str, var_value: str, default: str
) -> None:
    """Property 29: Environment variable substitution (default ignored when set).

    When an env var is set, the default value in ${VAR:-default} should be ignored.

    Feature: modular-birdnet, Property 29: Environment variable substitution
    **Validates: Requirements 7.2**
    """
    assume(var_name not in ("PATH", "HOME", "USER", "SHELL"))
    # The default must not contain } as it would break the ${VAR:-default} syntax
    assume("}" not in default)

    old_value = os.environ.get(var_name)
    try:
        os.environ[var_name] = var_value
        result = substitute_env_vars(f"${{{var_name}:-{default}}}")
        assert result == var_value
    finally:
        if old_value is not None:
            os.environ[var_name] = old_value
        else:
            os.environ.pop(var_name, None)


@pytest.mark.property_test
@settings(max_examples=100)
@given(var_name=env_var_name_st, default=env_var_value_st)
def test_env_var_substitution_default_used_when_unset(var_name: str, default: str) -> None:
    """Property 29: Environment variable substitution (default used when unset).

    When an env var is NOT set, the default value in ${VAR:-default} should be used.

    Feature: modular-birdnet, Property 29: Environment variable substitution
    **Validates: Requirements 7.2**
    """
    # Ensure the var is not set
    assume(var_name not in ("PATH", "HOME", "USER", "SHELL"))
    # The default value must not contain } as it would break the syntax
    assume("}" not in default)

    old_value = os.environ.get(var_name)
    try:
        os.environ.pop(var_name, None)
        result = substitute_env_vars(f"${{{var_name}:-{default}}}")
        assert result == default
    finally:
        if old_value is not None:
            os.environ[var_name] = old_value


@pytest.mark.property_test
@settings(max_examples=100)
@given(var_name=env_var_name_st, var_value=env_var_value_st)
def test_env_var_substitution_in_config_file(
    var_name: str, var_value: str, tmp_path_factory
) -> None:
    """Property 29: Environment variable substitution in config files.

    Environment variables referenced in YAML config files should be substituted
    when the config is loaded.

    Feature: modular-birdnet, Property 29: Environment variable substitution
    **Validates: Requirements 7.2**
    """
    assume(var_name not in ("PATH", "HOME", "USER", "SHELL"))

    old_value = os.environ.get(var_name)
    try:
        os.environ[var_name] = var_value
        tmp_path = tmp_path_factory.mktemp("config")
        cfg_file = tmp_path / "listener.yaml"
        cfg_file.write_text(textwrap.dedent(f"""\
            listener:
              id: "${{{var_name}}}"
              location: "garden"
        """))

        config = load_config(str(cfg_file), ListenerConfig)
        assert config.listener.id == var_value
    finally:
        if old_value is not None:
            os.environ[var_name] = old_value
        else:
            os.environ.pop(var_name, None)


# ---------------------------------------------------------------------------
# Property 30: Invalid configuration error messages
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(data=st.data())
def test_invalid_config_error_messages(data, tmp_path_factory) -> None:
    """Property 30: Invalid configuration error messages.

    For any invalid configuration file (malformed YAML, missing required fields,
    invalid values), the system should provide a clear error message indicating
    the specific problem.

    Feature: modular-birdnet, Property 30: Invalid configuration error messages
    **Validates: Requirements 7.6**
    """
    tmp_path = tmp_path_factory.mktemp("config")
    cfg_file = tmp_path / "bad.yaml"

    error_type = data.draw(
        st.sampled_from(["malformed_yaml", "empty_file", "non_mapping", "missing_required", "invalid_value"])
    )

    if error_type == "malformed_yaml":
        # Generate malformed YAML content
        cfg_file.write_text("listener:\n  id: [unterminated\n  bad: {also: broken")
        with pytest.raises(ConfigError) as exc_info:
            load_config(str(cfg_file), ListenerConfig)
        assert "Malformed YAML" in str(exc_info.value)

    elif error_type == "empty_file":
        cfg_file.write_text("")
        with pytest.raises(ConfigError) as exc_info:
            load_config(str(cfg_file), ListenerConfig)
        assert "empty" in str(exc_info.value).lower()

    elif error_type == "non_mapping":
        # YAML that parses to a list instead of a dict — use simple safe identifiers
        items = data.draw(
            st.lists(
                st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=10),
                min_size=1,
                max_size=5,
            )
        )
        yaml_content = "\n".join(f"- {item}" for item in items)
        cfg_file.write_text(yaml_content)
        with pytest.raises(ConfigError) as exc_info:
            load_config(str(cfg_file), ListenerConfig)
        assert "mapping" in str(exc_info.value).lower()

    elif error_type == "missing_required":
        # Valid YAML but missing required 'listener.id' field
        location = data.draw(identifier_st)
        cfg_file.write_text(textwrap.dedent(f"""\
            listener:
              location: "{location}"
        """))
        with pytest.raises(ConfigError) as exc_info:
            load_config(str(cfg_file), ListenerConfig)
        assert "Invalid configuration" in str(exc_info.value)

    elif error_type == "invalid_value":
        # Valid YAML but with invalid value types/ranges
        invalid_type = data.draw(st.sampled_from(["bad_port", "bad_channels", "bad_confidence"]))

        if invalid_type == "bad_port":
            bad_port = data.draw(st.sampled_from([0, -1, 70000, 99999]))
            cfg_file.write_text(textwrap.dedent(f"""\
                listener:
                  id: "l1"
                  location: "yard"
                message_queue:
                  port: {bad_port}
            """))
            with pytest.raises(ConfigError) as exc_info:
                load_config(str(cfg_file), ListenerConfig)
            assert "Invalid configuration" in str(exc_info.value)

        elif invalid_type == "bad_channels":
            bad_channels = data.draw(st.integers(min_value=3, max_value=100))
            cfg_file.write_text(textwrap.dedent(f"""\
                listener:
                  id: "l1"
                  location: "yard"
                  audio:
                    channels: {bad_channels}
            """))
            with pytest.raises(ConfigError) as exc_info:
                load_config(str(cfg_file), ListenerConfig)
            assert "Invalid configuration" in str(exc_info.value)

        elif invalid_type == "bad_confidence":
            bad_conf = data.draw(
                st.one_of(
                    st.floats(min_value=1.01, max_value=100.0, allow_nan=False, allow_infinity=False),
                    st.floats(min_value=-100.0, max_value=-0.01, allow_nan=False, allow_infinity=False),
                )
            )
            cfg_file.write_text(textwrap.dedent(f"""\
                decoder:
                  id: "d1"
                  model:
                    path: "/m.tflite"
                    labels_path: "/l.txt"
                  detection:
                    confidence_threshold: {bad_conf}
            """))
            with pytest.raises(ConfigError) as exc_info:
                load_config(str(cfg_file), DecoderConfig)
            assert "Invalid configuration" in str(exc_info.value)


@pytest.mark.property_test
@settings(max_examples=100)
@given(path_suffix=st.text(alphabet=string.ascii_letters + string.digits, min_size=5, max_size=20))
def test_file_not_found_error_message(path_suffix: str) -> None:
    """Property 30: File not found produces clear error.

    For any nonexistent config file path, ConfigError should be raised
    with a message indicating the file was not found.

    Feature: modular-birdnet, Property 30: Invalid configuration error messages
    **Validates: Requirements 7.6**
    """
    fake_path = f"/nonexistent/{path_suffix}.yaml"
    with pytest.raises(ConfigError) as exc_info:
        load_config(fake_path, ListenerConfig)
    assert "not found" in str(exc_info.value).lower()
