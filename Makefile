MOD 				:= ryzen_smu
VERSION				:= 0.3.0
TARGET				:= $(shell uname -r)
DKMS_ROOT_PATH			:= /usr/src/$(MOD)-$(VERSION)
DKMS_STAGE_DIR			?= $(DKMS_ROOT_PATH)

KERNEL_MODULES			:= /lib/modules/$(TARGET)

ifneq ("","$(wildcard /usr/src/linux-headers-$(TARGET)/*)")
	KERNEL_BUILD		:= /usr/src/linux-headers-$(TARGET)
else
ifneq ("","$(wildcard /usr/src/kernels/$(TARGET)/*)")
	KERNEL_BUILD		:= /usr/src/kernels/$(TARGET)
else
	KERNEL_BUILD		:= $(KERNEL_MODULES)/build
endif
endif

# A clang-built kernel records clang-only flags (-mstack-alignment,
# -mretpoline-external-thunk, ...) that gcc rejects, so match its toolchain
# unless LLVM= is given explicitly.
ifeq ($(origin LLVM), undefined)
ifneq ($(shell grep -qs '^CONFIG_CC_IS_CLANG=y' $(KERNEL_BUILD)/.config && echo y),)
LLVM				:= 1
endif
endif
KMAKE				:= $(MAKE) -C $(KERNEL_BUILD) M=$(CURDIR) $(if $(LLVM),LLVM=$(LLVM))

obj-m				:= $(MOD).o
$(MOD)-objs		 	:= drv.o smu.o

.PHONY: all modules clean dkms-stage dkms-install dkms-uninstall insmod checkmod

all: modules

debug:
	@$(KMAKE) ccflags-y+=-DDEBUG modules

modules:
	@$(KMAKE) modules

clean:
	@$(KMAKE) clean
	rm -rf *.o

define stage_dkms_sources
mkdir -p "$(1)"; \
cp -f "$(CURDIR)/Makefile" "$(CURDIR)/LICENSE" "$(CURDIR)"/*.c "$(CURDIR)"/*.h "$(1)/"; \
sed -e "s/@CFLGS@/${MCFLAGS}/" -e "s/@VERSION@/$(VERSION)/" "$(CURDIR)/dkms.conf" > "$(1)/dkms.conf"; \
printf '%s\n' "$(VERSION)" > "$(1)/VERSION"
endef

dkms-stage:
	set -e; $(call stage_dkms_sources,$(DKMS_STAGE_DIR))

# Print the DKMS architecture for TARGET. RPM kernels may use a more specific
# architecture than uname. DKMS_ARCH overrides detection for cross-target installs.
define resolve_dkms_arch
if [ -n "$(DKMS_ARCH)" ]; then printf '%s\n' "$(DKMS_ARCH)"; exit 0; fi; \
ID= ID_LIKE=; if [ -r /etc/os-release ]; then . /etc/os-release; fi; \
for distro in $${ID:-} $${ID_LIKE:-}; do \
    case "$$distro" in \
        debian|ubuntu|arch|gentoo) break ;; \
        fedora|rhel|centos|rocky|almalinux|nobara|bazzite|ol|suse|sles|opensuse|opensuse-*) \
            if owners=$$(rpm -qf --qf '%{NAME} %{ARCH}\n' "/lib/modules/$(TARGET)" 2>/dev/null); then \
                arch=$$(printf '%s\n' "$$owners" | awk 'NF == 2 && $$1 ~ /^kernel(-|$$)/ && $$2 != "noarch" && $$2 ~ /^[[:alnum:]_]+$$/ && !seen[$$2]++ { result = $$2; n++ } END { if (n == 1) print result }'); \
                if [ -n "$$arch" ]; then printf '%s\n' "$$arch"; exit 0; fi; \
            fi; break ;; \
    esac; \
done; \
uname -m
endef

.PHONY: dkms-arch
dkms-arch:
	@$(resolve_dkms_arch)

# DKMS 2.x and 3.x format the module/version differently. Only a matching
# installed copy (possibly with an archived original) qualifies for replacement.
dkms-install:
	@set -e; \
	status="$$(dkms status -m "$(MOD)" -v "$(VERSION)")"; \
	if [ -z "$$status" ]; then \
		$(call stage_dkms_sources,$(DKMS_ROOT_PATH)); \
		dkms add -m "$(MOD)" -v "$(VERSION)"; \
	fi; \
	arch="$$($(resolve_dkms_arch))"; \
	target_status() { \
		output="$$(LC_ALL=C dkms status -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$1" 2>&1)" || { printf '%s\n' "$$output" >&2; return 1; }; \
		printf '%s\n' "$$output"; \
	}; \
	reports_matching_install() { \
		row=$${2%" (original_module exists)"}; row=$${row%" (Original modules exist)"}; \
		case "$$row" in \
			"$(MOD)/$(VERSION), $(TARGET), $$1: installed"|"$(MOD), $(VERSION), $(TARGET), $$1: installed") return 0 ;; \
			*) return 1 ;; \
		esac; \
	}; \
	status="$$(target_status "$$arch")"; \
	if reports_matching_install "$$arch" "$$status"; then exit 0; fi; \
	hint='For a same-version architecture change, inspect existing kernel modules before retrying with DKMS_REPLACE_ARCH=<old architecture>.'; \
	old_arch="$(DKMS_REPLACE_ARCH)"; \
	case "$$status" in \
		*": installed "*) if [ -z "$$old_arch" ]; then printf '%s\n' "$$status" "$$hint" >&2; exit 1; fi ;; \
		*": built"*) ;; \
		*) dkms build -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$arch" ;; \
	esac; \
	set --; \
	if [ -n "$$old_arch" ]; then \
		previous="$$(target_status "$$old_arch")"; \
		if [ "$$old_arch" = "$$arch" ] || ! reports_matching_install "$$old_arch" "$$previous"; then \
			printf '%s\n' "Cannot verify $$old_arch as the installed architecture to replace for $(MOD)/$(VERSION) on $(TARGET)." "$$previous" >&2; exit 1; \
		fi; \
		case "$$status" in *": installed "*) dkms uninstall -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$arch" ;; esac; \
		set -- --force-version-override; \
	fi; \
	dkms install -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$arch" "$$@" || { rc=$$?; echo "$$hint" >&2; exit "$$rc"; }; \
	status="$$(target_status "$$arch")"; \
	if ! reports_matching_install "$$arch" "$$status"; then printf '%s\n' "Installation could not be verified for $(TARGET)/$$arch: $$status" "$$hint" >&2; exit 1; fi

dkms-uninstall:
	dkms remove ryzen_smu/$(VERSION) --all
	rm -rf $(DKMS_ROOT_PATH)

insmod:
	sudo rmmod $(MOD).ko; true
	sudo insmod $(MOD).ko

checkmod:
	lsmod | grep $(MOD)
	cat /proc/modules | grep $(MOD)
	cat /sys/kernel/$(MOD)_drv/drv_version
	modinfo $(MOD)
