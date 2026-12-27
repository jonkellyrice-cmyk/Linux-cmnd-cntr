# COPR "make srpm" hook: builds the source RPM from this checkout.
# COPR runs: make -f .copr/Makefile srpm outdir=<dir> spec=<spec>
SPEC := packaging/rpm/linux-command-center.spec
outdir ?= $(CURDIR)/out
VERSION := $(shell sed -n 's/^Version:[[:space:]]*//p' $(SPEC))
TOP := $(shell mktemp -d)

srpm:
	mkdir -p "$(TOP)/SOURCES" "$(outdir)"
	git archive --format=tar.gz --prefix=Linux-cmnd-cntr-$(VERSION)/ \
		-o "$(TOP)/SOURCES/Linux-cmnd-cntr-$(VERSION).tar.gz" HEAD
	rpmbuild -bs --define "_topdir $(TOP)" --define "_srcrpmdir $(outdir)" $(SPEC)
	rm -rf "$(TOP)"

.PHONY: srpm
