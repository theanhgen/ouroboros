"""The night crew: Ouroboros looking after repositories other than itself.

target       which repository a cycle works on, and where its state lives
sandbox      runs a target's own code without network, secrets or the home dir
detect       works out how to install and test a repository
mine         builds an exam from a repository's own past bug fixes
onboard      the one command that does all of that and writes the report
exam         lets the pipeline sit the exam
permissions  what it may do per repository and kind of change

Everything here is in forbidden_modification_paths: it decides what the agent
may merge, so the agent must not edit it.
"""
