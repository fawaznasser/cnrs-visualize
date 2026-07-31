use std::fmt::Debug;

use itertools::izip;
use ndarray::Array1;
use rstar::{primitives::GeomWithData, RTree};
use serde_derive::{Deserialize, Serialize};

use strum_macros::{Display, EnumString};

use crate::common::{config::builder::read_config, helpers::RISICOError};

#[derive(Debug, PartialEq, Eq, Hash, Copy, Clone, EnumString, Display, Serialize, Deserialize)]
#[strum(ascii_case_insensitive)]
pub enum ClusterMode {
    Mean,
    Median,
    Min,
    Max,
}

pub trait Grid {
    fn index(&self, lat: &f32, lon: &f32) -> Option<usize>;
    fn shape(&self) -> (usize, usize);
    fn indexes(&mut self, lats: &[f32], lons: &[f32]) -> Array1<Option<usize>>;
}

impl Debug for dyn Grid {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        write!(f, "Grid {:?}", self.shape())
    }
}

#[derive(Debug, Clone, Copy)]
pub struct RegularGrid {
    pub nrows: usize,
    pub ncols: usize,
    pub min_lat: f32,
    pub min_lon: f32,
    pub max_lat: f32,
    pub max_lon: f32,
    pub step_lat: f32,
    pub step_lon: f32,
}

impl RegularGrid {
    pub fn new(
        nrows: usize,
        ncols: usize,
        min_lat: f32,
        min_lon: f32,
        max_lat: f32,
        max_lon: f32,
    ) -> Self {
        let step_lat = (max_lat - min_lat) / (nrows - 1) as f32;
        let step_lon = (max_lon - min_lon) / (ncols - 1) as f32;
        RegularGrid {
            nrows,
            ncols,
            min_lat,
            min_lon,
            max_lat,
            max_lon,
            step_lat,
            step_lon,
        }
    }

    // pub fn project_to_grid(&self, lats: &[f32], lons: &[f32]) -> Vec<Array1<usize>> {
    //     let (nrows, ncols) = self.shape();

    //     let mut grid_indexes = vec![vec![]; nrows * ncols];

    //     izip!(lats, lons)
    //         .enumerate()
    //         .for_each(|(index, (lat, lon))| {
    //             if let Some(idx) = self.index(lat, lon) {
    //                 grid_indexes[idx].push(index);
    //             }
    //         });

    //     let indexes = grid_indexes
    //         .iter()
    //         .map(|v| Array1::from(v.to_owned()))
    //         .collect();
    //     indexes
    // }

    pub fn from_txt_file(grid_file: &str) -> Result<RegularGrid, RISICOError> {
        // read the file as text
        let config_map = read_config(grid_file)?;

        let nrows = config_map
            .get("GRIDNROWS")
            .and_then(|value| value.first())
            .expect("GRIDNROWS not found in grid file")
            .replace("f", "")
            .parse::<usize>()
            .expect("GRIDNROWS is not a number");
        let ncols = config_map
            .get("GRIDNCOLS")
            .and_then(|value| value.first())
            .expect("GRIDNCOLS not found in grid file")
            .replace("f", "")
            .parse::<usize>()
            .expect("GRIDNCOLS is not a number");
        let minlat = config_map
            .get("MINLAT")
            .and_then(|value| value.first())
            .expect("MINLAT not found in grid file")
            .replace("f", "")
            .parse::<f32>()
            .expect("MINLAT is not a number");
        let minlon = config_map
            .get("MINLON")
            .and_then(|value| value.first())
            .expect("MINLON not found in grid file")
            .replace("f", "")
            .parse::<f32>()
            .expect("MINLON is not a number");
        let maxlat = config_map
            .get("MAXLAT")
            .and_then(|value| value.first())
            .expect("MAXLAT not found in grid file")
            .replace("f", "")
            .parse::<f32>()
            .expect("MAXLAT is not a number");
        let maxlon = config_map
            .get("MAXLON")
            .and_then(|value| value.first())
            .expect("MAXLON not found in grid file")
            .replace("f", "")
            .parse::<f32>()
            .expect("MAXLON is not a number");

        let grid = RegularGrid::new(nrows, ncols, minlat, minlon, maxlat, maxlon);

        Ok(grid)
    }
}

impl Grid for RegularGrid {
    fn index(&self, lat: &f32, lon: &f32) -> Option<usize> {
        if lat < &(self.min_lat - self.step_lat / 2.0)
            || lat > &(self.max_lat + self.step_lat / 2.0)
            || lon < &(self.min_lon - self.step_lon / 2.0)
            || lon > &(self.max_lon + self.step_lon / 2.0)
        {
            return None;
        }
        let i = ((lat - self.min_lat) / self.step_lat).round() as usize;
        let j = ((lon - self.min_lon) / self.step_lon).round() as usize;
        if i >= self.nrows || j >= self.ncols {
            return None;
        }
        Some(i * self.ncols + j)
    }

    fn shape(&self) -> (usize, usize) {
        (self.nrows, self.ncols)
    }

    fn indexes(&mut self, lats: &[f32], lons: &[f32]) -> Array1<Option<usize>> {
        izip!(lats, lons)
            .map(|(lat, lon)| self.index(lat, lon))
            .collect::<Array1<_>>()
    }
}

#[derive(Debug)]
pub struct IrregularGrid {
    pub nrows: usize,
    pub ncols: usize,
    rectilinear_axes: Option<(Vec<f32>, Vec<f32>)>,
    tree: RTree<PointWithIndex>,
}

#[derive(Debug, Clone, Copy)]
pub struct BilinearSample {
    pub indexes: [usize; 4],
    pub weights: [f32; 4],
}

impl IrregularGrid {
    pub fn new(nrows: usize, ncols: usize, lats: Array1<f32>, lons: Array1<f32>) -> IrregularGrid {
        let points = izip!(&lats, &lons)
            .enumerate()
            .map(|(index, (lat, lon))| PointWithIndex::new([*lat, *lon], index))
            .collect::<Vec<_>>();
        let tree = RTree::bulk_load(points);
        let rectilinear_axes = if nrows >= 2
            && ncols >= 2
            && lats.len() == nrows * ncols
            && lons.len() == nrows * ncols
        {
            let latitude_axis = (0..nrows)
                .map(|row| lats[row * ncols])
                .collect::<Vec<_>>();
            let longitude_axis = (0..ncols).map(|column| lons[column]).collect::<Vec<_>>();
            let tolerance = 1e-5_f32;
            let regular = (0..nrows).all(|row| {
                (0..ncols).all(|column| {
                    let index = row * ncols + column;
                    (lats[index] - latitude_axis[row]).abs() <= tolerance
                        && (lons[index] - longitude_axis[column]).abs() <= tolerance
                })
            });
            regular.then_some((latitude_axis, longitude_axis))
        } else {
            None
        };

        IrregularGrid {
            nrows,
            ncols,
            rectilinear_axes,
            tree,
        }
    }

    fn bracket(axis: &[f32], value: f32) -> Option<(usize, usize, f32)> {
        if axis.len() < 2 || !value.is_finite() {
            return None;
        }
        axis.windows(2).enumerate().find_map(|(index, pair)| {
            let first = pair[0];
            let second = pair[1];
            let inside = (value >= first && value <= second)
                || (value <= first && value >= second);
            if !inside || first == second {
                return None;
            }
            Some((index, index + 1, (value - first) / (second - first)))
        })
    }

    pub fn bilinear_sample(&self, lat: &f32, lon: &f32) -> Option<BilinearSample> {
        let (latitude_axis, longitude_axis) = self.rectilinear_axes.as_ref()?;

        let (row0, row1, row_weight) = Self::bracket(latitude_axis, *lat)?;
        let (column0, column1, column_weight) = Self::bracket(longitude_axis, *lon)?;
        let lower_row_weight = 1.0 - row_weight;
        let lower_column_weight = 1.0 - column_weight;
        Some(BilinearSample {
            indexes: [
                row0 * self.ncols + column0,
                row0 * self.ncols + column1,
                row1 * self.ncols + column0,
                row1 * self.ncols + column1,
            ],
            weights: [
                lower_row_weight * lower_column_weight,
                lower_row_weight * column_weight,
                row_weight * lower_column_weight,
                row_weight * column_weight,
            ],
        })
    }
}

#[cfg(test)]
mod tests {
    use super::IrregularGrid;
    use ndarray::Array1;

    #[test]
    fn computes_bilinear_weights_for_a_rectilinear_mesh() {
        let grid = IrregularGrid::new(
            2,
            2,
            Array1::from(vec![33.0, 33.0, 34.0, 34.0]),
            Array1::from(vec![35.0, 36.0, 35.0, 36.0]),
        );

        let sample = grid.bilinear_sample(&33.5, &35.5).unwrap();

        assert_eq!(sample.indexes, [0, 1, 2, 3]);
        assert_eq!(sample.weights, [0.25, 0.25, 0.25, 0.25]);
    }
}

type PointWithIndex = GeomWithData<[f32; 2], usize>;

impl Grid for IrregularGrid {
    fn index(&self, lat: &f32, lon: &f32) -> Option<usize> {
        self.tree.nearest_neighbor(&[*lat, *lon]).map(|p| p.data)
    }

    fn shape(&self) -> (usize, usize) {
        (self.nrows, self.ncols)
    }

    fn indexes(&mut self, lats: &[f32], lons: &[f32]) -> Array1<Option<usize>> {
        izip!(lats, lons)
            .map(|(lat, lon)| self.index(lat, lon))
            .collect::<Array1<_>>()
    }
}
