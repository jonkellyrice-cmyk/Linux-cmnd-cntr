# COPR "make srpm" hook: builds the source RPM from this checkout.
# COPR runs: make -f .copr/Makefile srpm outdir=<dir> spec=<spec>, as root in a minimal chroot.
SPEC := packaging/rpm/linux-command-center.spec
outdir ?= $(CURDIR)/out

srpm:
	command -v git >/dev/null && command -v rpmbuild >/dev/null || dnf -y install git rpm-build
	git config --global --add safe.directory "$(CURDIR)"
	set -e; \
	version=$$(sed -n 's/^Version:[[:space:]]*//p' $(SPEC)); \
	top=$$(mktemp -d); trap 'rm -rf "$$top"' EXIT; \
	mkdir -p "$$top/SOURCES" "$(outdir)"; \
	git archive --format=tar.gz --prefix=Linux-cmnd-cntr-$$version/ \
		-o "$$top/SOURCES/Linux-cmnd-cntr-$$version.tar.gz" HEAD; \
	rpmbuild -bs --define "_topdir $$top" --define "_srcrpmdir $(outdir)" $(SPEC)

.PHONY: srpm
