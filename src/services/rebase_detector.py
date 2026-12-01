from typing import List, Optional

from ..lib.git_wrapper import GitWrapper
from ..lib.rebase_detection import find_rebased_branches


class RebaseDetector:
    """
    Identifies branches that have recently undergone a rebase operation.
    """

    def __init__(self, git_wrapper: GitWrapper):
        """
        Initializes the RebaseDetector.

        :param git_wrapper: An instance of the GitWrapper.
        """
        self.git_wrapper = git_wrapper

    def identify_rebased_branches(self, since: Optional[str] = None) -> List[str]:
        """
        Identifies branches that have recently undergone a rebase operation.

        Detection reads the reflog of HEAD and of every local branch and looks
        for git's ``rebase (finish): refs/heads/<branch>`` message.  Results are
        deduplicated and returned newest first.

        :param since: Optional cutoff (ISO date, 'today', 'yesterday' or
                      'N days ago'); branches rebased before it are omitted.
        :return: A list of rebased branch names.
        """
        return find_rebased_branches(
            self.git_wrapper.get_all_reflogs(), since=since
        )
