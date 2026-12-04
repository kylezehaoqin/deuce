{{ config(materialized='table') }}

-- ============================================================================
--  int_player_hand -- one row per player: the hand, by majority vote (D13).
--
--  Moved out of dim_players so an int_ model can read it: int_player_match_style
--  needs both players' hands to name the wing a drive went to, and an int_
--  model must not read a mart. One definition, two readers.
--
--  MAJORITY RULE (Kyle, 2026-11-25). A player's hand IS constant in reality,
--  but charters mistype it: 49 players have disagreeing rows. Nadal is L in
--  420 of 425 matches; of the other 5, two are hands SWAPPED with the opponent
--  (Gabashvili 2010, Wawrinka 2017), one a typo, two not entered. So `hand` is
--  the majority, and is_hand_tied is true only with NO majority -- a tie
--  (1 player). hand_agreement keeps the disagreement visible.
-- ============================================================================

with player_hands as (

    -- Unpivot the two-players-per-row match table. NULL hands (not entered)
    -- are not votes.
    select player_1_name as player_name, player_1_hand as hand
    from {{ ref('stg_matches') }}
    union all
    select player_2_name, player_2_hand
    from {{ ref('stg_matches') }}

),

hand_votes as (

    select player_name, hand, count(*) as votes
    from player_hands
    where player_name is not null and hand is not null
    group by 1, 2

),

majority as (

    -- Over match rows, not vote rows: mode() over hand_votes would see one row
    -- per hand. On a tie mode() returns the first in sort order; is_hand_tied
    -- flags it.
    select player_name, mode() within group (order by hand) as hand
    from player_hands
    where player_name is not null
    group by 1

),

agreement as (

    select
        player_name,
        max(votes)::numeric / sum(votes)                        as hand_agreement,
        -- A tie is the only case with no majority: e.g. L=1 R=1.
        count(*) filter (where votes = (select max(v.votes) from hand_votes v
                                        where v.player_name = hv.player_name)) > 1
                                                                as is_hand_tied
    from hand_votes hv
    group by 1

)

-- Every named player, including those with no hand ever entered (hand NULL).
select m.player_name, m.hand, a.hand_agreement, a.is_hand_tied
from majority m
left join agreement a using (player_name)
