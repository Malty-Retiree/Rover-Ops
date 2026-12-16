.PHONY: verify-linux verify-macos verify-store archive-store-local audit-store-archive verify

# Keep Xcode's generated output beside the checkout.  A checkout on an
# external development volume therefore keeps both DerivedData and archives
# off the system volume.  Override either value for a CI workspace.
ROVER_OPS_STORE_DERIVED_DATA ?= $(CURDIR)/.build/DerivedData/RoverOpsStore
ROVER_OPS_STORE_ARCHIVE ?= $(CURDIR)/.build/Archives/RoverOpsStore-Local.xcarchive
# Point this at a Companion installation's .venv/bin/python when the host
# Python does not include the project's pinned cryptography dependency.
ROVER_OPS_PYTHON ?= python3

verify-linux:
	$(ROVER_OPS_PYTHON) -m unittest discover -s DebHype-Ops -p 'test_*.py' -v
	PYTHONPATH=. $(ROVER_OPS_PYTHON) RoverOps/test_control.py
	PYTHONPATH=. $(ROVER_OPS_PYTHON) RoverOps/test_capabilities.py
	$(ROVER_OPS_PYTHON) -m unittest discover -s RoverOps -p 'test_distribution_policy.py' -v
	$(ROVER_OPS_PYTHON) -m unittest discover -s RoverOpsStore -p 'test_store_policy.py' -v

verify-macos:
	cd RoverOps && ./build.sh
	cd RoverOps && swiftc -DROVER_TEST -parse-as-library -module-cache-path /tmp/roverops-swift-cache -swift-version 5 -framework SwiftUI -framework AppKit -framework Security -framework LocalAuthentication -framework WebKit -lsqlite3 RoverOps.swift MissionStatus.swift CameraFeed.swift RoverConsole.swift LoginPipe.swift ReviewEngine.swift MapReviews.swift RoverCapabilities.swift CompanionState.swift CobraFlex.swift CobraConsole.swift TestCompanionState.swift -o /tmp/roverops-companion-state-tests && /tmp/roverops-companion-state-tests

verify-store:
	mkdir -p "$(ROVER_OPS_STORE_DERIVED_DATA)"
	xcodebuild -project RoverOpsStore/RoverOpsStore.xcodeproj -scheme RoverOpsStore -configuration Debug -derivedDataPath "$(ROVER_OPS_STORE_DERIVED_DATA)" CODE_SIGNING_ALLOWED=NO build
	cd RoverOpsStore && swiftc -module-cache-path /tmp/roverops-store-swift-cache -swift-version 5 RoverOpsStore/PairingHandoff.swift TestPairingHandoff.swift -o /tmp/roverops-store-pairing-tests && /tmp/roverops-store-pairing-tests
	python3 -m unittest discover -s RoverOpsStore -p 'test_store_policy.py' -v

# This is deliberately unsigned.  It demonstrates a universal Release build
# before a Developer ID / App Store signing identity is introduced.
archive-store-local:
	mkdir -p "$(ROVER_OPS_STORE_DERIVED_DATA)" "$(dir $(ROVER_OPS_STORE_ARCHIVE))"
	xcodebuild -project RoverOpsStore/RoverOpsStore.xcodeproj -scheme RoverOpsStore -configuration Release -derivedDataPath "$(ROVER_OPS_STORE_DERIVED_DATA)" -archivePath "$(ROVER_OPS_STORE_ARCHIVE)" CODE_SIGNING_ALLOWED=NO archive
	plutil -p "$(ROVER_OPS_STORE_ARCHIVE)/Info.plist"

audit-store-archive:
	sh ./scripts/audit_store_archive.sh "$(ROVER_OPS_STORE_ARCHIVE)"

verify: verify-linux
