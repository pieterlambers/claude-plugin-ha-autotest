# The test image: a Home Assistant of the same version as the live system, with its pytest helpers.
# Built by `run.py build`, which looks up the matching package and Python version.
ARG PYTHON=3.14
FROM python:${PYTHON}-slim
ARG PACKAGE
ARG HA_OVERRIDE=""
ARG EXTRA=""
RUN pip install --no-cache-dir "pytest-homeassistant-custom-component==${PACKAGE}"
# Fallback when no test package pins the live version yet: install exactly that version beside the newest package,
# add the camera requirements the helpers import, and point the helpers at functions that have moved.
# Home Assistant itself is not changed.
RUN if [ -n "$HA_OVERRIDE" ]; then \
      pip install --no-cache-dir "homeassistant==$HA_OVERRIDE" && \
      SITE=$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])') && \
      pip install --no-cache-dir $(python -c 'import json, sys; print(*json.load(open(sys.argv[1]))["requirements"])' \
        "$SITE/homeassistant/components/camera/manifest.json") && \
      if grep -q "def _clear_logger_overwrites" "$SITE/homeassistant/components/logger/helpers.py" 2>/dev/null; then \
        COMMON="$SITE/pytest_homeassistant_custom_component/common.py" && \
        sed -i -e '/^    _clear_logger_overwrites,$/d' \
          -e 's/^from homeassistant.config import IntegrationConfigInfo.*/&\nfrom homeassistant.components.logger.helpers import _clear_logger_overwrites/' "$COMMON"; \
      fi; \
    fi
RUN if [ -n "$EXTRA" ]; then pip install --no-cache-dir $EXTRA; fi
ENV PYTHONDONTWRITEBYTECODE=1
