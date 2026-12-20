# Makefile for dayzqt

# Variables
ENV_PYTHON := .venv/bin/python
PYTHON := python3
PIP := $(PYTHON) -m pip

# Check Python version (require 3.12+)
PYTHON_VERSION_MIN := 3.12
PYTHON_VERSION_OK := $(shell $(PYTHON) -c "import sys; print(sys.version_info >= tuple(map(int, '$(PYTHON_VERSION_MIN)'.split('.'))))" 2>/dev/null)

# Source-copy exclusions shared by the packaging targets (pkg, pkg-local,
# rpm, deb). Keep in sync with .gitignore: anything ignored must not ship
# in source archives — including .venv-* variants, logs and i18n-work.
RSYNC_EXCLUDES := --exclude=.git --exclude=.idea --exclude=.vscode \
	--exclude=.tools --exclude=__pycache__ --exclude='.venv*' \
	--exclude=build --exclude=dist --exclude='*.egg-info' \
	--exclude=htmlcov --exclude=.pytest_cache --exclude=.mypy_cache \
	--exclude=.ruff_cache --exclude=.dayzqt_cache --exclude=logs \
	--exclude=packaging \
	--exclude=reports --exclude=temp_cache --exclude=i18n-work \
	--exclude=node_modules --exclude='*.tar.gz' --exclude='*.pkg.tar.zst' \
	--exclude='*.rpm' --exclude='*.deb' --exclude='*.log' \
	--exclude='dayzqt_diagnostic_*' --exclude='*.prof' --exclude='*.pyc' \
	--exclude='*.db*' --exclude='*.sqlite*' --exclude='.coverage*' \
	--exclude='*.egg' --exclude='*.swp' --exclude='*~' \
	--exclude=pyrightconfig.json --exclude=.qoderignore \
	--exclude=.DS_Store --exclude=Thumbs.db --exclude=AppDir

# Baseline for the >500-lines ratchet in `make quality-gates`: files listed
# here are grandfathered; NEW files over the limit fail the gate. Shrink the
# baseline as files are split (entries that drop under 500 lines are reported).
LINE_LIMIT_BASELINE := scripts/quality_gates_baseline.txt

.PHONY: help install dev-install run test coverage coverage-ci i18n i18n-status i18n-translate i18n-apply clean format lint ruff ruff-fix type-check pylint pylint-lite quality quality-gates lock pkgbuild srcinfo pkg pkg-local rebuild-env icons-update rpm deb update-version update-maps appimage appimage-clean ci-local ci-local-appimage ci-local-rpm ci-local-deb ci-local-pkg ci-local-all requirements

help:
	@echo "dayzqt Makefile"
	@echo ""
	@echo "Usage:"
	@echo "  make install              Install the application using pip"
	@echo "  make dev-install          Install in editable mode with development dependencies"
	@echo "  make run                  Run the application from the local source"
	@echo "  make test                 Run all tests with pytest"
	@echo "  make coverage             Run tests with coverage report (HTML in htmlcov/)"
	@echo "  make coverage-ci          Run tests with coverage for CI (term + xml, 90% gate)"
	@echo "  make i18n                 Extract strings and update .po/.mo catalogs"
	@echo "  make i18n-status          Show translation coverage per locale"
	@echo "  make i18n-translate       Export untranslated/fuzzy strings to i18n-work/*.json"
	@echo "  make i18n-apply           Apply filled i18n-work/*.json back to .po catalogs"
	@echo "  make clean                Clean all build artifacts, caches, and virtual environment"
	@echo "  make format               Format code with black"
	@echo "  make lint                 Lint code with flake8"
	@echo "  make ruff                 Lint code with ruff (fast, complementary to flake8/pylint)"
	@echo "  make ruff-fix             Run ruff with --fix (auto-applies safe fixes)"
	@echo "  make type-check           Type check with mypy"
	@echo "  make pylint               Lint code with pylint for quality checks"
	@echo "  make pylint-lite          Lint code with pylint for quality checks (lighter)"
	@echo "  make quality              Run all quality checks (black, flake8, mypy, pylint)"
	@echo "  make quality-gates        Run quality gates (file length ratchet, resolve() audit)"
	@echo "  make pkgbuild             Generate PKGBUILD template for Arch Linux"
	@echo "  make srcinfo              Regenerate .SRCINFO from PKGBUILD (AUR metadata)"
	@echo "  make pkg                  Build and install the Arch Linux package (clean chroot)"
	@echo "  make pkg-local            Build the Arch Linux package locally (faster, no chroot)"
	@echo "  make rpm                  Build RPM package for Fedora/RHEL/CentOS"
	@echo "  make deb                  Build DEB package for Debian/Ubuntu"
	@echo "  make appimage             Build AppImage for Linux (portable, no distro install)"
	@echo "  make appimage-clean       Remove AppImage build artifacts (AppDir, venv, tools)"
	@echo "  make ci-local             Build the AppImage locally via CI-local script"
	@echo "  make ci-local-appimage    Build the AppImage via CI-local script"
	@echo "  make ci-local-rpm         Build the Fedora RPM via CI-local script"
	@echo "  make ci-local-deb         Build the Debian DEB via CI-local script"
	@echo "  make ci-local-pkg         Build the Arch PKG via CI-local script"
	@echo "  make ci-local-all         Build all four formats via CI-local script (with recap)"
	@echo "  make rebuild-env          Clean and rebuild the entire development environment"
	@echo "  make icons-update         Generate application icons from the source image"
	@echo "  make update-version       Synchronize version numbers across packaging files and About"
	@echo "  make requirements         Regenerate requirements*.txt (runtime, dev, appimage)"
	@echo "  make update-maps          Regenerate map filter constants from server APIs"

check-python-version:
	@if [ "$(PYTHON_VERSION_OK)" != "True" ]; then \
		echo "Error: Python $(PYTHON_VERSION_MIN) or higher is required. Please upgrade your Python installation."; \
		exit 1; \
	fi

install: check-python-version
	$(PIP) install .

dev-install: check-python-version
	$(PIP) install -e .[dev]
	@if [ ! -f pyrightconfig.json ] && [ -f pyrightconfig.json.example ]; then \
		cp pyrightconfig.json.example pyrightconfig.json; \
		echo "Created pyrightconfig.json from pyrightconfig.json.example"; \
	fi

run: check-python-version
	$(PYTHON) main.py

test: check-python-version
	$(ENV_PYTHON) -m pytest -v --tb=short -n auto

coverage: check-python-version
	@echo "Running tests with coverage..."
	$(ENV_PYTHON) -m pytest -n auto --cov=gui --cov=core --cov=tests --cov-report=html --cov-report=term-missing -vv
	@echo ""
	@echo "Coverage report generated in htmlcov/"
	@echo "Open htmlcov/index.html in your browser to view the report"

coverage-ci: check-python-version
	@echo "Running tests with coverage for CI (term + xml)..."
	$(ENV_PYTHON) -m pytest -n auto --cov=gui --cov=core --cov=tests \
		--cov-report=term-missing --cov-report=xml -q --cov-fail-under=90
	@echo "Coverage XML report generated: coverage.xml"
	@echo ""
	@echo "Coverage gate enforced at --cov-fail-under=90 (project target: >90%)."

i18n: check-python-version
	@echo "Extracting translatable strings to core/i18n/dayzqt.pot..."
	pybabel extract -k "_:1" -k "ngettext:1,2" \
		-o core/i18n/dayzqt.pot core gui main.py
	@echo "Updating .po catalogs..."
	@for lang in fr es pt de ru ja zh ar; do \
		mkdir -p core/i18n/locales/$$lang/LC_MESSAGES; \
		po_file=core/i18n/locales/$$lang/LC_MESSAGES/dayzqt.po; \
		if [ -f "$$po_file" ]; then \
			pybabel update -D dayzqt -i core/i18n/dayzqt.pot -d core/i18n/locales -l $$lang; \
		else \
			pybabel init -D dayzqt -i core/i18n/dayzqt.pot -d core/i18n/locales -l $$lang; \
		fi; \
	done
	@echo "Checking for fuzzy translations..."
	@fuzzy=0; \
	for po in core/i18n/locales/*/LC_MESSAGES/dayzqt.po; do \
		count=$$(grep -c '^#, fuzzy' "$$po" || true); \
		if [ "$$count" -gt 0 ]; then \
			echo "  $$po: $$count fuzzy entr(ies) need review"; \
			fuzzy=$$((fuzzy + count)); \
		fi; \
	done; \
	if [ "$$fuzzy" -gt 0 ]; then \
		echo "WARNING: $$fuzzy fuzzy translation(s) not reviewed; they fall back to English in the .mo."; \
		echo "  Review them or run 'make i18n-translate' / 'make i18n-apply'."; \
	fi
	@echo "Compiling .mo catalogs..."
	@for po in core/i18n/locales/*/LC_MESSAGES/dayzqt.po; do \
		msgfmt -o "$${po%.po}.mo" "$$po" || exit 1; \
	done
	@echo "Done. Edit the .po files under core/i18n/locales/, then re-run 'make i18n'."

i18n-status:
	$(ENV_PYTHON) scripts/i18n/i18n_status.py

i18n-translate:
	$(ENV_PYTHON) scripts/i18n/i18n_exchange.py export --out i18n-work $(if $(I18N_LANG),--lang $(I18N_LANG),)

i18n-apply:
	$(ENV_PYTHON) scripts/i18n/i18n_exchange.py import --dir i18n-work $(if $(I18N_LANG),--lang $(I18N_LANG),)
	@echo "Compiling .mo catalogs..."
	@for po in core/i18n/locales/*/LC_MESSAGES/dayzqt.po; do \
		msgfmt -o "$${po%.po}.mo" "$$po" || exit 1; \
	done
	@echo "Done. Verify coverage with 'make i18n-status'."

clean:
	@echo "Cleaning project artifacts..."
	rm -rf build/ dist/ *.egg-info/
	@find . -type d -name "__pycache__" -exec rm -rf {} +
	@find . -type f -name "*.pyc" -exec rm -f {} +
	rm -rf .pytest_cache/ .mypy_cache/ .ruff_cache/
	rm -rf .dayzqt_cache/ htmlcov/ coverage.xml .coverage
	@ls -t *.pkg.tar.zst 2>/dev/null | tail -n +3 | xargs -r rm -f
	rm -rf node_modules/ package-lock.json

format: check-python-version
	$(ENV_PYTHON) -m black core/ gui/ tests/ main.py

lint: check-python-version
	$(ENV_PYTHON) -m flake8 core/ gui/ tests/ main.py

ruff: check-python-version
	@echo "🦀 Running ruff (fast linter, complementary to flake8 + pylint)..."
	$(ENV_PYTHON) -m ruff check .

ruff-fix: check-python-version
	@echo "🦀 Running ruff with --fix (auto-applies safe fixes)..."
	$(ENV_PYTHON) -m ruff check --fix .

type-check: check-python-version
	$(ENV_PYTHON) -m mypy --config-file pyproject.toml --ignore-missing-imports . --exclude '(gui/vendor/.*|\.venv/.*|build/.*|dist/.*|scripts/.*|User_Source_Code/.*|dzgui/.*|conftest\.py)'

pylint-lite: check-python-version
	$(ENV_PYTHON) -m pylint core/ gui/ main.py --disable=all --enable=C,W --disable=W0212,W0201,W2301,W0603,C0301,C0302,R0801,R0902,R0903,R0913,R0914,R0915,R0401,R0912,R1705,C0103,C0115,C0116,C0303,W0107,W0621,W0404,C0413,C0415,W0611,W0612,W0613,W1309,W1514,W0718,W1510,R1711 --output-format=colorized --fail-under=7.8 --jobs=0 --min-similarity-lines=5

pylint: check-python-version
	$(ENV_PYTHON) -m pylint core/ gui/ main.py --disable=all --enable=C,W --disable=W0212,W0201,W2301,W0603,C0301,C0302,R0801,R0902,R0903,R0913,R0914,R0915,R0401,R0912,R1705,C0103,C0115,C0116,C0303,W0107,W0621,W0404,C0413,C0415,W0611,W0612,W0613,W1309,W1514,W0718,W1510,R1711 --output-format=colorized --fail-under=7.8 --jobs=0 --min-similarity-lines=5

quality: check-python-version
	@echo "🎯 Running all quality checks..."
	@echo "1/6: Formatting with black..."
	$(ENV_PYTHON) -m black core/ gui/ tests/ main.py
	@echo "2/6: Type checking with mypy..."
	$(ENV_PYTHON) -m mypy --strict core/ gui/ tests/ main.py
	@echo "3/6: Linting with flake8..."
	$(ENV_PYTHON) -m flake8 core/ gui/ tests/ main.py
	@echo "4/6: Quality checking with pyright..."
	$(ENV_PYTHON) -m pyright core/ gui/ tests/ main.py
	@echo "5/6: Running ruff..."
	$(ENV_PYTHON) -m ruff check .
	@echo "6/6: Quality checking with pylint..."
	$(ENV_PYTHON) -m pylint core/ gui/ main.py --disable=all --enable=C,W --disable=W0212,W0201,W2301,W0603,C0301,C0302,R0801,R0902,R0903,R0913,R0914,R0915,R0401,R0912,R1705,C0103,C0115,C0116,C0303,W0107,W0621,W0404,C0413,C0415,W0611,W0612,W0613,W1309,W1514,W0718,W1510,R1711 --output-format=colorized --fail-under=7.8 --jobs=0 --min-similarity-lines=5
	@echo "✅ All quality checks completed successfully!"

quality-gates: check-python-version
	@echo "🎯 Running quality gates..."
	@echo ""
	@echo "Gate 1: Max lines per file (threshold: 500 — ratchet baseline)"
	@if [ ! -f "$(LINE_LIMIT_BASELINE)" ]; then \
		echo "  ❌ Baseline file $(LINE_LIMIT_BASELINE) missing"; exit 1; \
	fi
	@cur=$$(mktemp) && base=$$(mktemp) && new=$$(mktemp) && stale=$$(mktemp) && \
	trap 'rm -f "$$cur" "$$base" "$$new" "$$stale"' EXIT; \
	find . -name "*.py" -not -path "./.venv*/*" -not -path "./.git/*" \
		-not -path "./build/*" -not -path "./dist/*" \
		| xargs wc -l 2>/dev/null | awk '$$1 > 500 {print $$2}' | sort > "$$cur"; \
	grep -vxF -f "$(LINE_LIMIT_BASELINE)" "$$cur" > "$$new" || true; \
	grep -vxF -f "$$cur" "$(LINE_LIMIT_BASELINE)" > "$$stale" || true; \
	if [ -s "$$new" ]; then \
		echo "  ❌ New files over 500 lines (split them or update the baseline consciously):"; \
		sed 's/^/     /' "$$new"; exit 1; \
	fi; \
	if [ -s "$$stale" ]; then \
		echo "  ⚠️  Baseline entries now under 500 lines — remove them from $(LINE_LIMIT_BASELINE):"; \
		sed 's/^/     /' "$$stale"; \
	fi; \
	echo "  ✅ No new files over 500 lines"
	@echo "Gate 2: Magic string resolve() calls (threshold: 0)"
	@count=$$(grep -rn "\.resolve(" --include="*.py" . 2>/dev/null | grep -v "composition_root" | grep -v test | grep -v __pycache__ | wc -l); \
	if [ "$$count" -eq 0 ]; then \
		echo "  ✅ No magic string .resolve() calls"; \
	else \
		echo "  ⚠️  Found $$count .resolve() calls (may be intentional)"; \
	fi
	@echo ""
	@echo "✅ All quality gates passed!"

update-maps: check-python-version
	@echo "Regenerating map filter constants from server APIs..."
	$(ENV_PYTHON) scripts/list_maps/list_maps_from_all_apis.py --apis dzsa steam --output-dir reports/maps --format both
	@echo "Constants written to core/constants/map_filter_constants.py"
	@echo "Review the diff before committing: git diff core/constants/map_filter_constants.py"

update-version: check-python-version
	@echo "Synchronizing version numbers..."
	$(ENV_PYTHON) scripts/update_version/update_version.py
	@echo "Version synchronization complete (About reads the version from pyproject.toml)."

requirements:
	@echo "Generating requirements.txt (runtime), requirements-dev.txt (dev) and requirements-appimage.txt (AppImage)..."
	uv pip compile pyproject.toml --no-deps -o requirements.txt
	uv pip compile pyproject.toml --extra=dev -o requirements-dev.txt
	uv pip compile pyproject.toml --extra=qt --no-deps -o requirements-appimage.txt
	@echo "Done. Install with: pip install -r requirements.txt (users) or -r requirements-dev.txt (devs)"

pkgbuild: check-python-version
	@echo "Generating PKGBUILD template for Arch Linux..."
	@if [ ! -f "packaging/arch/PKGBUILD" ]; then \
		PKG_VER=$$($(ENV_PYTHON) -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"); \
		sed "s/__PKGVER__/$${PKG_VER}/" packaging/arch/PKGBUILD.template > packaging/arch/PKGBUILD; \
		echo "PKGBUILD template created successfully."; \
	else \
		echo "PKGBUILD already exists. Edit it manually for your packaging needs."; \
	fi

srcinfo:
	@echo "Regenerating .SRCINFO from PKGBUILD..."
	@(cd packaging/arch && makepkg --printsrcinfo) > packaging/arch/.SRCINFO
	@echo ".SRCINFO updated."

# Build Arch Linux package
pkg: check-python-version
	@echo "Building Arch Linux package using devtools (chroot)..."
	@if ! command -v extra-x86_64-build > /dev/null 2>&1; then \
		echo "Error: 'devtools' package is not installed. Please run 'sudo pacman -S devtools'."; \
		exit 1; \
	fi
	@if [ ! -f /var/lib/archbuild/extra-x86_64/root/etc/os-release ]; then \
		echo "Error: devtools chroot not found at /var/lib/archbuild/extra-x86_64/root."; \
		echo "Create it once with: sudo mkarchroot /var/lib/archbuild/extra-x86_64/root base-devel"; \
		echo "(or run 'sudo devtools' for the interactive setup)."; \
		echo "Alternatively use 'make pkg-local' to build without a chroot."; \
		exit 1; \
	fi
	@echo "--- Preparing to build Arch package for dayzqt ---"
	@PKG_VER=$$($(ENV_PYTHON) -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"); \
	ARCHIVE_NAME="dayzqt-$${PKG_VER}.tar.gz"; \
	BUILD_DIR="/tmp/dayzqt_build"; \
	SRC_COPY_DIR="/tmp/dayzqt_src_copy"; \
	echo "Package version: $${PKG_VER}"; \
	echo "Archive name: $${ARCHIVE_NAME}"; \
	\
	echo "Creating a temporary copy of source files to avoid 'file changed as we read it' errors..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	mkdir -p "$${SRC_COPY_DIR}"; \
	rsync -a $(RSYNC_EXCLUDES) . "$${SRC_COPY_DIR}/"; \
	\
	echo "Creating source archive from temporary copy..."; \
	if ! tar -C "$${SRC_COPY_DIR}" -czf "$${ARCHIVE_NAME}" --transform "s|^\./|dayzqt-$${PKG_VER}/|" .; then \
		echo "Error: Failed to create source archive with tar."; \
		exit 1; \
	fi; \
	\
	echo "Preparing temporary build directory ($${BUILD_DIR})..."; \
	rm -rf "$${BUILD_DIR}"; \
	mkdir -p "$${BUILD_DIR}"; \
	cp packaging/arch/PKGBUILD "$${BUILD_DIR}/"; \
	mv "$${ARCHIVE_NAME}" "$${BUILD_DIR}/"; \
	sed -i 's|^source=.*|source=("$${_pkgname}-$${pkgver}.tar.gz")|' "$${BUILD_DIR}/PKGBUILD"; \
	\
	echo "Running build process in temporary directory using devtools..."; \
	(cd "$${BUILD_DIR}" && \
		echo "Updating checksums..." && \
		updpkgsums && \
		echo "Running extra-x86_64-build..." && \
		if ! extra-x86_64-build; then \
			echo "Error: extra-x86_64-build failed."; \
			exit 1; \
		fi \
	) || exit 1; \
	\
	echo "Moving final package to project root..."; \
	mv "$${BUILD_DIR}"/*.pkg.tar.zst .; \
	\
	echo "Cleaning up temporary directories..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	rm -rf "$${BUILD_DIR}"; \
	\
	echo "--- Build process completed successfully! ---"

# Build Arch Linux package locally (faster, uses host system)
pkg-local: check-python-version
	@echo "Building Arch Linux package locally (using makepkg)..."
	@echo "--- Preparing to build Arch package for dayzqt ---"
	@PKG_VER=$$($(ENV_PYTHON) -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"); \
	ARCHIVE_NAME="dayzqt-$${PKG_VER}.tar.gz"; \
	BUILD_DIR="/tmp/dayzqt_build_local"; \
	SRC_COPY_DIR="/tmp/dayzqt_src_copy_local"; \
	echo "Package version: $${PKG_VER}"; \
	\
	echo "Creating a temporary copy of source files..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	mkdir -p "$${SRC_COPY_DIR}"; \
	rsync -a $(RSYNC_EXCLUDES) . "$${SRC_COPY_DIR}/"; \
	\
	echo "Creating source archive..."; \
	if ! tar -C "$${SRC_COPY_DIR}" -czf "$${ARCHIVE_NAME}" --transform "s|^\./|dayzqt-$${PKG_VER}/|" .; then \
		echo "Error: Failed to create source archive."; \
		exit 1; \
	fi; \
	\
	echo "Preparing build directory ($${BUILD_DIR})..."; \
	rm -rf "$${BUILD_DIR}"; \
	mkdir -p "$${BUILD_DIR}"; \
	cp packaging/arch/PKGBUILD "$${BUILD_DIR}/"; \
	mv "$${ARCHIVE_NAME}" "$${BUILD_DIR}/"; \
	sed -i 's|^source=.*|source=("$${_pkgname}-$${pkgver}.tar.gz")|' "$${BUILD_DIR}/PKGBUILD"; \
	\
	echo "Running makepkg..."; \
	(cd "$${BUILD_DIR}" && \
		echo "Updating checksums..." && \
		updpkgsums && \
		makepkg -s --noconfirm \
	) || exit 1; \
	\
	echo "Moving final package to project root..."; \
	mv "$${BUILD_DIR}"/*.pkg.tar.zst .; \
	\
	echo "Cleaning up..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	rm -rf "$${BUILD_DIR}"; \
	\
	echo "--- Local build completed successfully! ---"

rebuild-env: clean
	@echo "--- Rebuilding environment ---"
	@echo "Creating new virtual environment..."
	@rm -rf .venv/
	@$(PYTHON) -m venv .venv

	@echo "Installing project in editable mode with dev dependencies..."
	@.venv/bin/pip install -e .[dev]
	@if [ ! -f pyrightconfig.json ] && [ -f pyrightconfig.json.example ]; then \
		cp pyrightconfig.json.example pyrightconfig.json; \
		echo "Created pyrightconfig.json from pyrightconfig.json.example"; \
	fi

	@if [ -f "package.json" ]; then \
		if ! command -v npm > /dev/null 2>&1; then \
			echo "Warning: 'npm' is not installed. Skipping Node.js dependency installation."; \
			exit 0; \
		fi; \
		echo "Installing Node.js dependencies..."; \
		npm install; \
	fi

	@echo ""
	@echo "To activate the new environment, run:"
	@echo "source .venv/bin/activate"
	@echo "--- Project rebuild complete! ---"

icons-update: check-python-version
	@echo "Updating application icons..."
	@SOURCE_IMAGE="gui/resources/images/dayzqt_512.png"; \
	DEST_DIR="gui/resources/icons/hicolor"; \
	APP_NAME="dayzqt"; \
	\
	if ! command -v convert > /dev/null 2>&1; then \
		echo "Error: 'imagemagick' is not installed. Please install it to continue."; \
		exit 1; \
	fi; \
	\
	if [ ! -f "$$SOURCE_IMAGE" ]; then \
		echo "Error: Source image '$$SOURCE_IMAGE' not found in the project root."; \
		exit 1; \
	fi; \
	\
	echo "Generating icons from $$SOURCE_IMAGE..."; \
	\
	for size in 16 24 32 48 64 128 256 512; do \
		size_dir="$$DEST_DIR/$${size}x$${size}/apps"; \
		mkdir -p "$$size_dir"; \
		convert "$$SOURCE_IMAGE" -resize "$${size}x$${size}" "$$size_dir/$${APP_NAME}.png"; \
		echo "Created $${size}x$${size} icon in $$size_dir"; \
	done;

# Build RPM package for Fedora/RHEL/CentOS
rpm: check-python-version
	@echo "Building RPM package..."
	@PKG_VER=$$($(ENV_PYTHON) -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"); \
	ARCHIVE_NAME="dayzqt-$${PKG_VER}.tar.gz"; \
	SRC_COPY_DIR="/tmp/dayzqt_src_copy_rpm"; \
	RPM_BUILD_DIR="/tmp/rpmbuild"; \
	echo "Package version: $${PKG_VER}"; \
	\
	if ! command -v rpmbuild > /dev/null 2>&1; then \
		echo "Error: 'rpmbuild' is not installed. Please run 'sudo pacman -S rpm-tools'."; \
		exit 1; \
	fi; \
	\
	if [ ! -f "packaging/fedora/dayzqt.spec" ]; then \
		echo "Error: 'packaging/fedora/dayzqt.spec' not found. Cannot build RPM package."; \
		exit 1; \
	fi; \
	\
	echo "Creating source archive..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	mkdir -p "$${SRC_COPY_DIR}"; \
	rsync -a $(RSYNC_EXCLUDES) . "$${SRC_COPY_DIR}/"; \
	\
	if ! tar -C "$${SRC_COPY_DIR}" -czf "$${ARCHIVE_NAME}" --transform "s|^\./|dayzqt-$${PKG_VER}/|" .; then \
		echo "Error: Failed to create source archive."; \
		exit 1; \
	fi; \
	\
	echo "Setting up RPM build environment..."; \
	rm -rf "$${RPM_BUILD_DIR}"; \
	mkdir -p "$${RPM_BUILD_DIR}"/{SOURCES,SPECS,BUILD,RPMS,SRPMS}; \
	cp packaging/fedora/dayzqt.spec "$${RPM_BUILD_DIR}/SPECS/"; \
	mv "$${ARCHIVE_NAME}" "$${RPM_BUILD_DIR}/SOURCES/"; \
	\
	echo "Building RPM package..."; \
	rpmbuild -ba "$${RPM_BUILD_DIR}/SPECS/dayzqt.spec" \
		--define "_topdir $${RPM_BUILD_DIR}" \
		--define "_sourcedir $${RPM_BUILD_DIR}/SOURCES" \
		--define "_builddir $${RPM_BUILD_DIR}/BUILD" \
		--define "_rpmdir $${RPM_BUILD_DIR}/RPMS" \
		--define "_srcrpmdir $${RPM_BUILD_DIR}/SRPMS" || exit 1; \
	\
	echo "Copying RPM package to project root..."; \
	cp "$${RPM_BUILD_DIR}"/RPMS/noarch/*.rpm .; \
	\
	echo "Cleaning up..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	rm -rf "$${RPM_BUILD_DIR}"; \
	\
	echo "--- RPM package build completed successfully! ---"

# Build DEB package for Debian/Ubuntu
deb: check-python-version
	@echo "Building DEB package..."
	@PKG_VER=$$($(ENV_PYTHON) -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"); \
	ARCHIVE_NAME="dayzqt_$${PKG_VER}.orig.tar.gz"; \
	DEB_BUILD_DIR="/tmp/dayzqt_deb_build"; \
	SRC_COPY_DIR="/tmp/dayzqt_src_copy_deb"; \
	echo "Package version: $${PKG_VER}"; \
	\
	if ! command -v dpkg-buildpackage > /dev/null 2>&1; then \
		echo "Error: 'dpkg-buildpackage' is not installed. Please run 'sudo apt install devscripts debhelper'."; \
		exit 1; \
	fi; \
	\
	if [ ! -d "packaging/debian" ]; then \
		echo "Error: 'packaging/debian/' directory not found. Cannot build DEB package."; \
		exit 1; \
	fi; \
	\
	if command -v dpkg-checkbuilddeps > /dev/null 2>&1 && \
		! dpkg-checkbuilddeps packaging/debian/control; then \
		echo "Error: Debian build dependencies are missing (listed above)."; \
		echo "On Debian/Ubuntu: sudo apt install build-essential devscripts debhelper"; \
		echo "On other distributions: build inside a Debian chroot or container"; \
		echo "(see packaging/PACKAGING.md — sbuild or podman/docker options)."; \
		exit 1; \
	fi; \
	\
	echo "Creating source archive..."; \
	rm -rf "$${SRC_COPY_DIR}"; \
	mkdir -p "$${SRC_COPY_DIR}"; \
	rsync -a $(RSYNC_EXCLUDES) . "$${SRC_COPY_DIR}/"; \
	\
	mkdir -p "$${SRC_COPY_DIR}/debian"; \
	cp packaging/debian/* "$${SRC_COPY_DIR}/debian/"; \
	\
	if ! tar -C "$${SRC_COPY_DIR}" -czf "$${ARCHIVE_NAME}" --transform "s|^\./|dayzqt_$${PKG_VER}/|" .; then \
		echo "Error: Failed to create source archive."; \
		exit 1; \
	fi; \
	\
	echo "Setting up DEB build environment..."; \
	rm -rf "$${DEB_BUILD_DIR}"; \
	mkdir -p "$${DEB_BUILD_DIR}"; \
	mv "$${SRC_COPY_DIR}" "$${DEB_BUILD_DIR}/dayzqt_$${PKG_VER}"; \
	mv "$${ARCHIVE_NAME}" "$${DEB_BUILD_DIR}/"; \
	\
	echo "Building DEB package..."; \
	(cd "$${DEB_BUILD_DIR}/dayzqt_$${PKG_VER}" && \
		dpkg-buildpackage -us -uc -b) || exit 1; \
	\
	echo "Copying DEB package to project root..."; \
	cp "$${DEB_BUILD_DIR}"/*.deb .; \
	\
	echo "Cleaning up..."; \
	rm -rf "$${DEB_BUILD_DIR}"; \
	rm -rf "$${SRC_COPY_DIR}"; \
	\
	echo "--- DEB package build completed successfully! ---"

# Build a portable AppImage (PyInstaller onedir + linuxdeploy).
# Uses packaging/appimage/build_appimage.sh; see that script for the steps.
appimage: check-python-version
	@echo "Building DayZQt AppImage..."
	ENV_PYTHON="$(ENV_PYTHON)" bash packaging/appimage/build_appimage.sh
	@echo "Done. The AppImage is in the project root (DayZQt-*-x86_64.AppImage)."

# Remove AppImage build artifacts: AppDir, PyInstaller output, dedicated venv,
# downloaded linuxdeploy tools.
appimage-clean:
	@echo "Cleaning AppImage build artifacts..."
	rm -rf AppDir/ dist/dayzqt/ build/ .venv-appimage/ .linuxdeploy-tools/ *.egg-info/
	@echo "AppImage artifacts cleaned."

# Build packages locally via CI-local script (bubblewrap + user namespaces,
# no Docker/Podman). Each target extracts the release tag, syncs the version,
# builds in an isolated /var/build, and copies only the final artefact to the
# project root.
ci-local: ci-local-appimage

ci-local-appimage:
	./scripts/ci-local/ci-local.sh --appimage

ci-local-rpm:
	./scripts/ci-local/ci-local.sh --rpm

ci-local-deb:
	./scripts/ci-local/ci-local.sh --deb

ci-local-pkg:
	./scripts/ci-local/ci-local.sh --pkg

ci-local-all:
	./scripts/ci-local/ci-local.sh --all
