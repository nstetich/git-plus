#!/usr/bin/env python3
# Copyright 2013 Tomo Krajina
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import sys
import os
import os.path as path
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import git
from . import utils

from typing import *

# Prefix for git command output:
PREFIX = '\t'

args = sys.argv[1:]
# If true, projects with same git command output will be groupped together:
group_by_output = True

# -c switch in command line, if true execute only if project not changed (i.e.
# the `git --porcelain` output is empty:
only_if_changed = False


def is_ignored(project: str) -> bool:
    return project in ignore_projects


def collect_repositories(dirname: str, depth: int, repositories: List[Tuple[str, str]]) -> None:
    """Collect all git repositories in the directory tree."""
    abs_dir_name = os.path.abspath(dirname)
    for file_name in os.listdir(dirname):
        if not single_project or single_project == file_name:
            full_path = os.path.join(abs_dir_name, file_name)

            if path.isdir(full_path):
                if path.exists('%s/.git' % full_path):
                    if not is_ignored(file_name):
                        repositories.append((abs_dir_name, file_name))
                elif depth > 1:
                    collect_repositories(full_path, depth - 1, repositories)


def execute_on_project(current_path: str, file_name: str, git_cmd: List[str],
                       grep_pattern: Optional[str], check_if_changed: bool,
                       is_grouped: bool) -> Tuple[str, str]:
    """Execute git command on a single project. Returns (project_name, output)."""
    dir_path = '%s/%s' % (current_path, file_name)

    output = ''
    execute = True

    if check_if_changed:
        # Run git status --porcelain in the project directory
        check_cmd = ['git', '-C', dir_path, 'status', '--porcelain']
        executed, result = git.execute_command(check_cmd, output=False)
        merge_not_finished = path.exists('%s/.git/MERGE_HEAD' % dir_path)
        execute = bool(result.strip() or merge_not_finished)
        if not execute:
            output = PREFIX + 'Not changed'

    if execute:
        # Prepend -C flag to run git command in the project directory
        if git_cmd[0] == 'git':
            cmd_with_dir = [git_cmd[0], '-C', dir_path] + git_cmd[1:]
        else:
            # For non-git commands (like gitk), change directory
            original_dir = os.getcwd()
            try:
                os.chdir(dir_path)
                executed, result = git.execute_command(git_cmd, output=False, prefix=PREFIX, grep=grep_pattern)
                result = result.rstrip()
            finally:
                os.chdir(original_dir)

            if not executed:
                output = '\tError executing:%s:%s' % (git_cmd, result)
            elif result:
                output = result
            else:
                output = '\tOK'
            return (file_name, output)

        executed, result = git.execute_command(cmd_with_dir, output=False, prefix=PREFIX, grep=grep_pattern)
        result = result.rstrip()

        if not executed:
            output = '\tError executing:%s:%s' % (git_cmd, result)
        elif result:
            output = result
        else:
            output = '\tOK'

    return (file_name, output)

show_progress = True

# If true, projects with same git command output will be groupped together:
group_by_output = False

# Check if to group results by output:
# Set by:
# 	git config --global 'multi.groupbyoutput' 1
# Unset by:
# 	git config --global --unset 'multi.groupbyoutput'
config_properties = git.get_config_properties()
group_by_output_config_key = 'multi.groupbyoutput'
if group_by_output_config_key in config_properties:
    group_by_output_config_value = config_properties[group_by_output_config_key]

    if group_by_output_config_value:
        if group_by_output_config_value.lower() in ('true', '1'):
            group_by_output = True

# Check if to do backup of projects:
backup = utils.has_arg(args, 'a', 'archive')

# Check if needed to be executed on only one project:
single_project = utils.get_arg(args, 'p', 'project')
if single_project and single_project[-1] == '/':
    single_project = single_project[: -1]

# Check projects which we don't need to be part of git multi commands execution:
ignore_projects: List[str] = []
except_projects = utils.get_arg(args, 'e', 'except')
if except_projects:
    ignore_projects = [x.strip() for x in except_projects.split(",")]

# Check if to execute only on projects which contain some changes:
only_if_changed = utils.has_arg(args, 'c', 'changed')

# Output only the current branch for all projects:
branch = utils.has_arg(args, 'b', 'branch')
branch_verbose = utils.has_arg(args, 'bv', 'branch-verbose')

# Specify depth for recursive search
depth = int(utils.get_arg(args, 'd', 'depth') or "1")

# Compute projects to be executed:
if path.exists('.multigit_ignore'):
    f = open('.multigit_ignore')
    for line in f:
        project = line.strip()
        ignore_projects.append(project)
    print('Ignoring:', ', '.join(ignore_projects))
    f.close()

# Execute backup?
if backup:
    now = datetime.datetime.now().strftime('%Y-%m-%d-%H-%M')
    tar_name = 'git-repositories-%s.tar' % (now)

    executed, output = git.execute_command('tar cvf %s */.git */.gitignore' % tar_name, output=True)

    print('Saved git repositories to %s' % tar_name)

    sys.exit(0)

grep = None

# If no specific command is entered (i.e. only 'git multi'):
git_command = ['status', '-s']
if args:
    git_command = args

if branch_verbose:
    git_command = ['branch', '-v']
    group_by_output = True
    grep = '* '
elif branch:
    git_command = ['branch']
    grep = '* '

if git_command[0] == 'gitk':
    git_command = git_command
else:
    git_command.insert(0, 'git')

print('--------------------------------------------------------------------------------')
if grep:
    print('Executing: %s | grep %s' % (' '.join(git_command), grep))
else:
    print('Executing %s' % ' '.join(git_command))
print('--------------------------------------------------------------------------------')

# Used when group_by_output == True, keys are output, values are a list of projects
outputs: Dict[str, List[str]] = {}

# Collect all repositories first
repositories: List[Tuple[str, str]] = []
collect_repositories(os.getcwd(), depth, repositories)

if show_progress and group_by_output:
    print('Progress:', end=' ')
    sys.stdout.flush()

# Determine number of workers (max 10 to avoid overwhelming the system)
max_workers = min(10, len(repositories)) if repositories else 1

# Execute commands in parallel using ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=max_workers) as executor:
    # Submit all tasks
    future_to_project = {
        executor.submit(execute_on_project, current_path, file_name, git_command,
                       grep, only_if_changed, group_by_output): (current_path, file_name)
        for current_path, file_name in repositories
    }

    # Process results as they complete
    for future in as_completed(future_to_project):
        current_path, file_name = future_to_project[future]
        try:
            project_name, output = future.result()

            if show_progress and group_by_output:
                print('*', end=' ')
                sys.stdout.flush()

            if group_by_output:
                if output in outputs:
                    outputs[output].append(project_name)
                else:
                    outputs[output] = [project_name]
            else:
                # Output immediately for non-grouped mode
                print('%s:' % project_name)
                print(output)

        except Exception as exc:
            print(f'\n{file_name} generated an exception: {exc}')

if show_progress and group_by_output:
    print()
    print('--------------------------------------------------------------------------------')

# If group_by_output, then output them now:
if group_by_output:
    result_outputs = []
    output_keys = list(outputs.keys())
    output_keys.sort()
    for output in output_keys:
        projects = outputs[output]
        projects.sort()

        result_outputs.append([', '.join(projects) + ':', output])
        print()

    result_outputs.sort()
    for key, value in result_outputs:
        print(key)
        print(value)
        print()
