.PHONY: verify-linux verify-macos verify

verify-linux:
	python3 -m unittest discover -s DebHype-Ops -p 'test_*.py' -v
	PYTHONPATH=. python3 RoverOps/test_control.py
	PYTHONPATH=. python3 RoverOps/test_capabilities.py
	python3 -m unittest discover -s RoverOps -p 'test_distribution_policy.py' -v

verify-macos:
	cd RoverOps && ./build.sh
	cd RoverOps && swiftc -DROVER_TEST -parse-as-library -module-cache-path /tmp/roverops-swift-cache -swift-version 5 -framework SwiftUI -framework AppKit -framework Security -framework LocalAuthentication -framework WebKit -lsqlite3 RoverOps.swift MissionStatus.swift CameraFeed.swift RoverConsole.swift LoginPipe.swift ReviewEngine.swift MapReviews.swift RoverCapabilities.swift CompanionState.swift CobraFlex.swift CobraConsole.swift TestCompanionState.swift -o /tmp/roverops-companion-state-tests && /tmp/roverops-companion-state-tests

verify: verify-linux
