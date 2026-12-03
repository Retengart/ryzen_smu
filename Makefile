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

dkms-install:
	@set -e; \
	status="$$(dkms status -m "$(MOD)" -v "$(VERSION)")"; \
	if [ -z "$$status" ]; then \
		$(call stage_dkms_sources,$(DKMS_ROOT_PATH)); \
		dkms add -m "$(MOD)" -v "$(VERSION)"; \
	fi; \
	arch="$$($(resolve_dkms_arch))"; \
	status="$$(dkms status -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$arch")"; \
	case "$$status" in \
		*": installed"*) exit 0 ;; \
		*": built"*) ;; \
		*) dkms build -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$arch" ;; \
	esac; \
	dkms install -m "$(MOD)" -v "$(VERSION)" -k "$(TARGET)" -a "$$arch"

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
