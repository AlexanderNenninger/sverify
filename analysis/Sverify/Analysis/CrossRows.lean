import Sverify.Core.Rel

/-!
# Cross products of relations (#958, ruling 429)

Facts about `crossRows`, the rows of a cross product, and `crossAll`, the cross
product of several relations: associativity, units, filters and maps that
split over the two sides, and the permutations that reorder the sides. The
normal forms of join regions (`Sverify.Analysis.Normal`) and the optimizer's
replay with moves (#2245) both read them from here.
-/

namespace Substrait

/-- The rows of the cross product of several relations, left to right. -/
def crossAll : List Relation → Relation
  | [] => [[]]
  | x :: xs => crossRows x (crossAll xs)

theorem crossRows_assoc (xs ys zs : Relation) :
    crossRows (crossRows xs ys) zs = crossRows xs (crossRows ys zs) := by
  simp [crossRows, List.flatMap_assoc, List.flatMap_map, List.map_flatMap, List.map_map,
    Function.comp_def, List.append_assoc]

theorem crossRows_unit_left (ys : Relation) : crossRows [[]] ys = ys := by
  simp [crossRows]

theorem crossRows_unit_right (xs : Relation) : crossRows xs [[]] = xs := by
  simp [crossRows]

theorem crossAll_append (xs ys : List Relation) :
    crossAll (xs ++ ys) = crossRows (crossAll xs) (crossAll ys) := by
  induction xs with
  | nil => simp [crossAll, crossRows_unit_left]
  | cons x xs ih => simp [crossAll, ih, crossRows_assoc]

/-- A filter and a map on each side of a cross product are one filter and one
map on the cross product, where they read each side's part of a row. -/
theorem crossRows_filter_map {xs ys : Relation} {kx ky k : Row → Bool} {fx fy f : Row → Row}
    (hk : ∀ x ∈ xs, ∀ y ∈ ys, k (x ++ y) = (kx x && ky y))
    (hf : ∀ x ∈ xs, ∀ y ∈ ys, f (x ++ y) = fx x ++ fy y) :
    ((crossRows xs ys).filter k).map f = crossRows ((xs.filter kx).map fx) ((ys.filter ky).map fy) := by
  induction xs with
  | nil => simp [crossRows]
  | cons x xs ih =>
    have ih := ih (fun x' hx' => hk x' (.tail _ hx')) (fun x' hx' => hf x' (.tail _ hx'))
    have hk0 := hk x (.head _)
    have hf0 := hf x (.head _)
    simp only [crossRows, List.flatMap_cons, List.filter_append, List.map_append] at ih ⊢
    rw [ih]
    cases hx : kx x
    · have : (ys.map (x ++ ·)).filter k = [] := by
        simp only [List.filter_map, List.map_eq_nil_iff, List.filter_eq_nil_iff, Function.comp_apply]
        intro y hy; simp [hk0 y hy, hx]
      simp [hx, this]
    · simp only [List.filter_cons, hx, ↓reduceIte, List.map_cons, List.flatMap_cons]
      congr 1
      rw [List.filter_map, List.map_map, List.map_map]
      have hfil : ys.filter (k ∘ (x ++ ·)) = ys.filter ky := List.filter_congr fun y hy => by
        simp [hk0 y hy, hx]
      rw [hfil]
      exact List.map_congr_left fun y hy => by
        simp [hf0 y (List.mem_filter.1 hy).1]

/-- A map that keeps each row's left part maps the right side alone. -/
theorem crossRows_map_right {xs ys : Relation} {g h : Row → Row}
    (hg : ∀ x ∈ xs, ∀ y ∈ ys, g (x ++ y) = x ++ h y) :
    (crossRows xs ys).map g = crossRows xs (ys.map h) := by
  induction xs with
  | nil => simp [crossRows]
  | cons x xs ih =>
    simp only [crossRows, List.flatMap_cons, List.map_append, List.map_map] at ih ⊢
    rw [ih fun x' hx' => hg x' (.tail _ hx')]
    congr 1
    exact List.map_congr_left fun y hy => by simp [hg x (.head _) y hy]

/-- Reordering the right side reorders the cross product. -/
theorem crossRows_perm_right {xs ys ys' : Relation} (h : ys.Perm ys') :
    (crossRows xs ys).Perm (crossRows xs ys') := by
  induction xs with
  | nil => simp [crossRows]
  | cons x xs ih =>
    simp only [crossRows, List.flatMap_cons] at ih ⊢
    exact (h.map _).append ih

theorem perm_flatMap_append {α β : Type} {ys : List α} {F G : α → List β} :
    (ys.flatMap fun y => F y ++ G y).Perm (ys.flatMap F ++ ys.flatMap G) := by
  induction ys with
  | nil => simp
  | cons y ys ih =>
    simp only [List.flatMap_cons, List.append_assoc]
    exact ((ih.append_left (G y)).trans (List.perm_append_comm_assoc _ _ _)).append_left (F y)

/-- The two loops of a nested `flatMap` commute, up to the order of the
results. -/
theorem perm_flatMap_comm {α β γ : Type} {xs : List α} {ys : List β} {f : α → β → List γ} :
    (xs.flatMap fun x => ys.flatMap (f x)).Perm (ys.flatMap fun y => xs.flatMap fun x => f x y) := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    simp only [List.flatMap_cons]
    exact (ih.append_left _).trans perm_flatMap_append.symm

/-- **Swapping the first two sides** of a cross product of three reorders its
rows: a map that swaps the two parts of every row gives the other product's
rows, up to their order. -/
theorem crossRows_swap {xs ys zs : Relation} {h : Row → Row}
    (hh : ∀ x ∈ xs, ∀ y ∈ ys, ∀ z ∈ zs, h (x ++ (y ++ z)) = y ++ (x ++ z)) :
    ((crossRows xs (crossRows ys zs)).map h).Perm (crossRows ys (crossRows xs zs)) := by
  have : (crossRows xs (crossRows ys zs)).map h =
      xs.flatMap fun x => ys.flatMap fun y => zs.map fun z => y ++ (x ++ z) := by
    simp only [crossRows, List.map_flatMap, List.map_map]
    refine flatMap_congr fun x hx => flatMap_congr fun y hy => List.map_congr_left fun z hz => ?_
    simp [hh x hx y hy z hz]
  rw [this]
  simp only [crossRows, List.map_flatMap, List.map_map, Function.comp_def]
  exact perm_flatMap_comm (f := fun x y => zs.map fun z => y ++ (x ++ z))

end Substrait
